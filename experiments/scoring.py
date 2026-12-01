"""Offline catalog evaluation with exact canonical identities and Unicode source offsets.

score() takes gold and model packets, each with criteria/opportunities/assignments
row lists, and the original request/product record lists. Missing prediction lists
are empty. Gold is checked as evaluation input. Malformed predictions count as
false positives. IDs, keys, values, and kinds are case-sensitive. Values use JSON
equality with distinct representations for false, 0, and "0".

The report contains

* criteria and opportunities: overall and per_kind micro counts/precision/recall/F1.
* assignments: micro counts/precision/recall/F1 for distinct SKU facts.
* exact_evidence: criteria and assignments scored with exact oracle proof bounds.
* evidence: before covers all incoming concrete rows; after covers rows surviving
  local schema, source ownership, and evidence checks. Both show valid/total/rate.
  Oracle comparisons are excluded from this local filter.
* coverage: explicit request and concrete-criterion denominators and abstentions.
* failures: reported execution errors, missing request outputs, malformed packets,
  rejected rows by reason, and excess predictions for already matched facts.
* by_family and macro_family: per-family counts and equal-family averages.
* family_bootstrap_95: percentile intervals on micro precision/recall/F1 from
  resampling whole families with replacement. Unattributed FPs are held fixed.

Ranges are half-open offsets into unmodified Python strings (Unicode code points).
Each distinct oracle fact can yield at most one TP. Additional predictions cost
one FP each. Multiple oracle rows for the same fact supply alternative proofs.
An unresolved criterion is scored against the unresolved oracle class and counts
as an abstention from a concrete decision. Ratios with zero denominators are 0.
"""

import json
import math
import random
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence


KINDS = ("covered", "missing_value", "missing_attribute", "derivable", "unresolved")
ACTIONABLE = ("missing_value", "missing_attribute", "derivable")
DOMAINS = ("criteria", "opportunities", "assignments")
RATES = ("precision", "recall", "f1")
UNATTRIBUTED = "__unattributed__"


def _ratio(n, d):
    return n / d if d else 0.0


def _metrics(tp, predicted, support):
    return {
        "tp": tp, "fp": predicted - tp, "fn": support - tp,
        "support": support, "predicted": predicted,
        "precision": _ratio(tp, predicted), "recall": _ratio(tp, support),
        "f1": _ratio(2 * tp, predicted + support),
    }


def _valid_text(value):
    return isinstance(value, str) and bool(value.strip())


def _lookup(index, key):
    return index.get(key) if isinstance(key, str) else None


def _sources(rows, product=False):
    sources = {}
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("Source records must be mappings")
        for field in ("id", "family") + (("product_id",) if product else ()):
            if not _valid_text(row.get(field)):
                raise ValueError(f"Missing source {field}")
        if not isinstance(row.get("text"), str) or row["id"] in sources:
            raise ValueError(f"Invalid text or duplicate source ID {row['id']!r}")
        if row["family"] == UNATTRIBUTED:
            raise ValueError(f"Reserved family name {UNATTRIBUTED!r}")
        sources[row["id"]] = row
    return sources


def _slice_ok(row, source):
    start, end, quote = row.get("start"), row.get("end"), row.get("quote")
    return (
        source is not None and type(start) is int and type(end) is int
        and _valid_text(quote) and 0 <= start < end <= len(source["text"])
        and source["text"][start:end] == quote
    )


def _packet_rows(packet, domain, malformed=None):
    value = packet.get(domain, [])
    if isinstance(value, (list, tuple)):
        return value
    if malformed is None:
        raise ValueError(f"Gold {domain} must be a list")
    malformed[domain] += 1
    # A non-list payload is an erroneous output, even if it is an empty object.
    return [None]


def _json_value(row):
    if "value" not in row:
        raise ValueError("missing_value_field")
    return json.dumps(row["value"], ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _assess(domain, row, requests, products, families):
    """Return family, kind, fact identity, proof, raw slice validity, rejection."""
    row = row if isinstance(row, Mapping) else {}
    given = row.get("family")
    family = given if isinstance(given, str) and given in families else UNATTRIBUTED
    kind = row.get("kind") if domain != "assignments" else None
    if domain == "criteria":
        source = _lookup(requests, row.get("request_id"))
    elif domain == "assignments":
        source = _lookup(products, row.get("record_id"))
    else:
        source = None
    if source is not None:
        family = source["family"]
    kinds = KINDS if domain == "criteria" else ACTIONABLE
    if domain != "assignments" and kind not in kinds:
        kind = "__invalid__"
    concrete = domain == "assignments" or (domain == "criteria" and kind != "unresolved")
    raw_valid = _slice_ok(row, source) if concrete else None

    def rejected(reason):
        return family, kind, None, None, raw_valid, reason

    if not row:
        return rejected("malformed_row")
    if domain != "opportunities" and source is None:
        return rejected("unknown_request" if domain == "criteria" else "unknown_record")
    if family == UNATTRIBUTED or given != family:
        return rejected("wrong_family")
    if domain == "assignments" and row.get("product_id") != source["product_id"]:
        return rejected("wrong_product")
    if kind == "__invalid__":
        return rejected("invalid_kind")
    key = row.get("key")
    if kind == "unresolved" and key in (None, ""):
        key = ""
    elif not _valid_text(key):
        return rejected("invalid_key")
    try:
        if kind == "unresolved" and row.get("value") in (None, ""):
            value = '""'
        elif domain != "opportunities" or kind == "missing_value":
            value = _json_value(row)
        else:
            value = None
    except (ValueError, TypeError, RecursionError):
        return rejected("invalid_value")
    if concrete and not raw_valid:
        return rejected("invalid_quote")
    if domain == "criteria":
        identity = (family, source["id"], key, value, kind)
    elif domain == "assignments":
        identity = (family, source["product_id"], key, value)
    else:
        identity = (family, key, kind, value)
    has_proof = concrete or (kind == "unresolved" and _slice_ok(row, source))
    proof = (source["id"], row["start"], row["end"]) if has_proof else None
    return family, kind, identity, proof, raw_valid, None


def _proof_supports(proof, allowed):
    record, start, end = proof
    return any(record == doc and start <= lo and end >= hi for doc, lo, hi in allowed)


def _rates(counter):
    return _metrics(counter["tp"], counter["predicted"], counter["support"])


def _measure(valid, total):
    return {"valid": valid, "total": total, "rate": _ratio(valid, total)}


def _summary(values):
    return {rate: _ratio(sum(v[rate] for v in values), len(values)) for rate in RATES}


def _percentile(samples, q):
    index = (len(samples) - 1) * q
    left = math.floor(index)
    return samples[left] + (samples[math.ceil(index)] - samples[left]) * (index - left)


def _family_intervals(reports, n, seed):
    if type(n) is not int or n < 0:
        raise ValueError("bootstrap_samples must be a nonnegative integer")
    families = sorted(set(reports[0]) - {UNATTRIBUTED})
    result = {"samples": n, "seed": seed, "families": len(families), "intervals": {}}
    if not n or not families:
        return result
    rng = random.Random(seed)
    samples = {d: {r: [] for r in RATES} for d in DOMAINS}
    # Use identical family multiplicities for both systems in a paired comparison.
    for _ in range(n):
        weights = Counter(rng.choices(families, k=len(families)))
        weights[UNATTRIBUTED] = 1
        for domain in DOMAINS:
            rates = []
            for report in reports:
                counts = [0, 0, 0]
                for family, weight in weights.items():
                    if family in report:
                        group = report[family][domain]
                        for i, key in enumerate(("tp", "predicted", "support")):
                            counts[i] += group[key] * weight
                rates.append(_metrics(*counts))
            for rate in RATES:
                value = rates[-1][rate] - rates[0][rate] if len(rates) == 2 else rates[0][rate]
                samples[domain][rate].append(value)
    for domain, measures in samples.items():
        result["intervals"][domain] = {}
        for rate, values in measures.items():
            values.sort()
            result["intervals"][domain][rate] = [
                _percentile(values, 0.025), _percentile(values, 0.975)
            ]
    return result


def score(expected, predicted, requests, products, *, bootstrap_samples=1000, seed=1729):
    """Score one packet against independent gold and original source text."""
    if not isinstance(expected, Mapping):
        raise ValueError("Expected packet must be a mapping")
    malformed = Counter()
    if not isinstance(predicted, Mapping):
        malformed["packet"] += 1
        predicted = {}
    request_index = _sources(requests)
    product_index = _sources(products, product=True)
    families = {r["family"] for r in (*request_index.values(), *product_index.values())}
    # Family may also be explicit on gold opportunities for a catalog-only evaluation.
    for row in _packet_rows(expected, "opportunities"):
        if isinstance(row, Mapping) and _valid_text(row.get("family")):
            families.add(row["family"])
    if UNATTRIBUTED in families:
        raise ValueError(f"Reserved family name {UNATTRIBUTED!r}")

    by_family = {f: {d: Counter() for d in DOMAINS} for f in sorted(families)}
    by_family[UNATTRIBUTED] = {d: Counter() for d in DOMAINS}
    result = {}
    exact = {}
    evidence = {}
    rejection = {}
    duplicate = {}
    abstentions = 0
    responded, concrete, abstained = set(), set(), set()

    for domain in DOMAINS:
        kinds = KINDS if domain == "criteria" else ACTIONABLE
        by_kind = {k: Counter() for k in kinds} if domain != "assignments" else {}
        oracle = defaultdict(set)
        total, strict = Counter(), Counter()
        quote_counts = Counter()
        reasons = Counter()
        duplicate[domain] = 0
        for row in _packet_rows(expected, domain):
            family, kind, identity, proof, _, bad = _assess(
                domain, row, request_index, product_index, families)
            if bad:
                raise ValueError(f"Invalid gold {domain} row ({bad}): {row!r}")
            if identity not in oracle:
                total["support"] += 1
                by_family[family][domain]["support"] += 1
                if by_kind:
                    by_kind[kind]["support"] += 1
            oracle[identity].add(proof)
        matched, strict_matched = set(), set()
        for row in _packet_rows(predicted, domain, malformed):
            family, kind, identity, proof, raw_valid, bad = _assess(
                domain, row, request_index, product_index, families)
            counters = [total, by_family[family][domain]]
            if domain != "assignments":
                counters.append(by_kind.setdefault(kind, Counter()))
            for c in counters:
                c["predicted"] += 1
            if raw_valid is not None:
                quote_counts["raw"] += 1
                quote_counts["valid"] += int(raw_valid)
                quote_counts["surviving"] += int(bad is None)
            if domain == "criteria" and isinstance(row, Mapping):
                req = _lookup(request_index, row.get("request_id"))
                if kind == "unresolved":
                    abstentions += 1
                if req is not None:
                    responded.add(req["id"])
                    if not bad:
                        (abstained if kind == "unresolved" else concrete).add(req["id"])
            if bad:
                reasons[bad] += 1
                continue
            if identity not in oracle:
                reasons["unexpected_fact"] += 1
                continue
            proofs = oracle[identity]
            if proof in proofs:
                strict_matched.add(identity)
            if domain == "assignments" and not _proof_supports(proof, proofs):
                reasons["unsupported_fact"] += 1
                continue
            if identity in matched:
                duplicate[domain] += 1
                continue
            matched.add(identity)
            for c in counters:
                c["tp"] += 1
        metrics = _rates(total)
        if domain == "assignments":
            result[domain] = metrics
        else:
            result[domain] = {"overall": metrics, "per_kind": {
                k: _rates(v) for k, v in by_kind.items()
            }}
        if domain != "opportunities":
            strict.update(total)
            strict["tp"] = len(strict_matched)
            exact[domain] = _rates(strict)
            evidence[domain] = {
                "before": _measure(quote_counts["valid"], quote_counts["raw"]),
                "after": _measure(quote_counts["surviving"], quote_counts["surviving"]),
                "rejected": quote_counts["raw"] - quote_counts["surviving"],
            }
        rejection[domain] = dict(sorted(reasons.items()))

    raw_errors = _packet_rows(predicted, "errors", malformed)
    error_requests = {
        row["request_id"] for row in raw_errors if isinstance(row, Mapping)
        and _lookup(request_index, row.get("request_id")) is not None
    }
    no_rows = sorted(request_index.keys() - responded)
    concrete_gold = result["criteria"]["per_kind"]
    result["coverage"] = {
        "requests": len(request_index), "requests_with_rows": len(responded),
        "requests_with_concrete_rows": len(concrete),
        "requests_with_only_abstentions": len(abstained - concrete),
        "request_concrete_rate": _ratio(len(concrete), len(request_index)),
        "abstention_rows": abstentions,
        "concrete_gold": sum(concrete_gold[k]["support"] for k in KINDS[:-1]),
        "concrete_matched": sum(concrete_gold[k]["tp"] for k in KINDS[:-1]),
    }
    result["failures"] = {
        "reported_errors": len(raw_errors), "error_requests": sorted(error_requests),
        "requests_without_rows": no_rows, "malformed_packets": dict(malformed),
        "rejected": rejection, "duplicates": duplicate,
    }
    result["exact_evidence"], result["evidence"] = exact, evidence
    result["by_family"] = {
        f: {d: _rates(c) for d, c in domains.items()} for f, domains in by_family.items()
        if f != UNATTRIBUTED or any(c["predicted"] for c in domains.values())
    }
    result["macro_family"] = {}
    for domain in DOMAINS:
        observed = [result["by_family"][f][domain] for f in sorted(families)]
        active = [r for r in observed if r["support"] or r["predicted"]]
        result["macro_family"][domain] = {"families": len(active), **_summary(active)}
    result["family_bootstrap_95"] = _family_intervals(
        [result["by_family"]], bootstrap_samples, seed)
    return result


def compare_paired(expected, baseline, candidate, requests, products, *,
                   bootstrap_samples=1000, seed=1729):
    """Return candidate minus baseline micro rates with paired family-bootstrap CIs."""
    left = score(expected, baseline, requests, products, bootstrap_samples=0)
    right = score(expected, candidate, requests, products, bootstrap_samples=0)
    delta = {}
    for domain in DOMAINS:
        l, r = left[domain], right[domain]
        if domain != "assignments":
            l, r = l["overall"], r["overall"]
        delta[domain] = {rate: r[rate] - l[rate] for rate in RATES}
    return {"delta": delta, "family_bootstrap_95": _family_intervals(
        [left["by_family"], right["by_family"]], bootstrap_samples, seed)}


def retrieval_metrics(expected, retrieved, *, k=5):
    """Score query->oracle ID collections against query->ranked document ID lists.

    Duplicate retrieved IDs consume a rank and can earn one hit each. Missing
    rankings are empty. Extra queries contribute zero precision. Macro recall,
    hit rate, MRR and nDCG use queries with positive oracle support. Precision
    uses k slots per query including unfilled slots. Binary gains are used.
    """
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    if not isinstance(expected, Mapping) or not isinstance(retrieved, Mapping):
        raise ValueError("Retrieval inputs must be mappings")
    queries = expected.keys() | retrieved.keys()
    hits = total_relevant = relevant_queries = hit_queries = 0
    rr = recall = ndcg = 0.0
    for query in sorted(queries):
        oracle = expected.get(query, ())
        ranking = retrieved.get(query, ())
        if not isinstance(oracle, (list, tuple, set, frozenset)) or not isinstance(
            ranking, Sequence
        ) or isinstance(ranking, (str, bytes)):
            raise ValueError("Specify a collection of oracle IDs and a ranked list of retrieved IDs")
        if any(not _valid_text(i) for i in (*oracle, *ranking)):
            raise ValueError("Document IDs must be nonempty strings")
        relevant = set(oracle)
        seen = set()
        ranks = []
        for i, doc in enumerate(ranking[:k], 1):
            if doc in relevant and doc not in seen:
                ranks.append(i)
            seen.add(doc)
        hits += len(ranks)
        total_relevant += len(relevant)
        if relevant:
            relevant_queries += 1
            recall += len(ranks) / len(relevant)
            if ranks:
                hit_queries += 1
                rr += 1 / ranks[0]
                ideal = sum(1 / math.log2(i + 1) for i in range(1, min(k, len(relevant)) + 1))
                ndcg += sum(1 / math.log2(i + 1) for i in ranks) / ideal
    return {
        "k": k, "queries": len(queries), "relevant_queries": relevant_queries,
        "missing_rankings": len(expected.keys() - retrieved.keys()),
        "extra_queries": len(retrieved.keys() - expected.keys()),
        "hits": hits, "relevant": total_relevant, "hit_queries": hit_queries,
        "precision_at_k": _ratio(hits, k * len(queries)),
        "recall_at_k": _ratio(recall, relevant_queries),
        "micro_recall_at_k": _ratio(hits, total_relevant),
        "mrr_at_k": _ratio(rr, relevant_queries),
        "hit_rate_at_k": _ratio(hit_queries, relevant_queries),
        "ndcg_at_k": _ratio(ndcg, relevant_queries),
    }
