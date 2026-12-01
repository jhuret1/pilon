"""Replay isolated native Extract and Induct on the frozen public development split."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

from pilon.loop.extraction import extract
from pilon.loop.projection import build_projection

from .retrieval_study import DEV_SHA, DOMAINS, ROOT, canonical, digest, load_public_inputs, make_cases
from .scoring import score


OUT = ROOT / "experiments/results/stages-dev/summary.json"
GAP = dict(missing_attribute="schema_gap", missing_value="value_gap", derivable="filter_proposal")
ARMS = ("oracle", "parser")
SOURCE_FILES = (
    "experiments/stage_study.py", "experiments/retrieval_study.py", "experiments/scoring.py",
    "src/pilon/loop/extraction.py", "src/pilon/loop/projection.py", "src/pilon/facets/engine.py",
)


def oracle_conflicts(corpus):
    """Recover opposing explicit claims that the accepted-fact inventory omits."""
    catalog = corpus["catalog-facts.jsonl"]
    labels = defaultdict(set)
    for row in catalog:
        labels[row["family"], row["quote"]].add((row["key"], row["value"]))
    # These two in-scope supplier sentences occur only on a disputed product.
    # Both canonical values are present elsewhere in the frozen public family.
    labels["paint_roller_sleeves", "Two spare covers accompany the first sleeve."].add(
        ("sleeve_pack_band", "multipack"))
    labels["poele", "La fonte intérieure porte une couche d’émail."].add(
        ("surface_cuisson", "fonte émaillée"))
    candidates = {(r["family"], r["key"]) for r in corpus["expected.json"]["opportunities"]}
    claims = defaultdict(list)
    for row in corpus["products.jsonl"]:
        offset = 0
        for line in row["text"].splitlines(keepends=True):
            quote = line.rstrip("\r\n")
            meanings = labels.get((row["family"], quote), set())
            if len(meanings) > 1:
                raise ValueError(f"Ambiguous oracle quote in {row['id']}")
            for key, value in meanings:
                if (row["family"], key) in candidates:
                    claims[row["family"], row["product_id"], key].append(dict(
                        family=row["family"], key=key, product_id=row["product_id"], value=value,
                        record_id=row["id"], start=offset, end=offset + len(quote), quote=quote))
            offset += len(line)
    accepted = {(r["family"], r["product_id"], r["key"]) for r in catalog}
    conflicts = []
    for identity, rows in claims.items():
        if len({r["value"] for r in rows}) > 1:
            if identity in accepted:
                raise ValueError("Disputed fact also appears among accepted oracle assignments")
            conflicts.extend(rows)
    return conflicts


def oracle_extractor(case, facts):
    by_record = defaultdict(list)
    for row in facts:
        if (row["family"], row["key"]) == (case["family"], case["key"]):
            by_record[row["record_id"]].append(dict(row, label=row["key"]))

    def callback(candidate, source):
        return by_record[source["id"]]

    return callback


def run_extract(snapshot, callback):
    candidate, sources, model = json.loads(snapshot)
    result = extract(candidate, sources, model, exhaustive=True, extractor=callback)
    if result["source_records"] != sources:
        raise ValueError("Selected source identities or content changed")
    # Match the extension filter in the pipeline after native product conflict resolution.
    requested = candidate["requested_value"]
    assignments = result["assignments"]
    if requested:
        assignments = [row for row in assignments if row["value"].casefold() == requested.casefold()]
    # Exclude timing from the replay identity; preserve proof, blocked and unresolved inputs.
    projected_input = {k: result[k] for k in (
        "candidate_key", "status", "conflicts", "unknown_products", "source_records")}
    projected_input["assignments"] = assignments
    return projected_input, len(result["assignments"]) - len(assignments)


def assignment_rows(family, key, assignments):
    for row in assignments:
        # One prediction per SKU fact. Keep every alternate proof in the audit.
        proof = min(row["evidence"], key=lambda p: (p["record_id"], p["start"], p["end"]))
        yield dict(family=family, key=key, product_id=row["product_id"], value=row["value"],
                   **{k: proof[k] for k in ("record_id", "start", "end", "quote")})


def schema_opportunities(family, changes):
    """Translate only operations observable in the native projection's schema diff."""
    for change in changes:
        key = change["key"]
        if change["op"] == "add":
            yield dict(family=family, key=key, kind="missing_attribute", value="")
        elif change["op"] == "update":
            old = change["before"]["values"]
            for value in change["after"]["values"]:
                if value not in old:
                    yield dict(family=family, key=key, kind="missing_value", value=value)
        else:
            raise ValueError(f"Unknown schema operation {change['op']}")


def blocked_audit(blocked):
    # The native unknown-product rows repeat the product ID as their details.
    # Preserve these losslessly as a list, and all other reasons verbatim.
    unknown, other = [], []
    for row in blocked:
        if row["reason"] == "unknown_product" and row.get("details") == row.get("product_id"):
            unknown.append(row["product_id"])
        else:
            other.append(row)
    return dict(unknown_products=sorted(unknown), other=other)


def measure_domain(domain, corpus):
    cases, families = make_cases(domain, corpus)
    model = corpus["model.json"]
    expected = {k: corpus["expected.json"][k] for k in ("opportunities", "assignments")}
    oracle_facts = corpus["catalog-facts.jsonl"] + oracle_conflicts(corpus)
    packets = defaultdict(lambda: defaultdict(list))
    audit = []
    for case in cases:
        op = case["opportunity"]
        family, key = op["family"], op["key"]
        facet = next((f for f in model["facets"] if f["key"] == key and family in f["scopes"]), {})
        candidate = dict(case["candidate"], gap_type=GAP[op["kind"]], requested_value=op["value"],
                         definition=facet.get("definition", ""),
                         aliases=sorted(set(facet.get("aliases", []) + case["candidate"]["aliases"])))
        # Immutable serialized originals. Each Extract and each Induct call starts anew.
        snapshot = canonical([candidate, families[family], model])
        entry = dict(candidate=candidate, input_sha256=digest(json.loads(snapshot)),
                     source_ids=case["source_ids"], oracle_kind=op["kind"], arms={})
        for arm in ARMS:
            callback = oracle_extractor(op, oracle_facts) if arm == "oracle" else None
            extracted, other_values = run_extract(snapshot, callback)
            extracted_rows = list(assignment_rows(family, key, extracted["assignments"]))
            if arm == "parser":
                packets["extract_parser"]["assignments"].extend(extracted_rows)
            candidate_copy, sources_copy, model_copy = json.loads(snapshot)
            frozen_extract = canonical(extracted)
            if sources_copy != extracted["source_records"]:
                raise ValueError("Induct input source mismatch")
            proposal = build_projection(model_copy, [candidate_copy], [json.loads(frozen_extract)])
            changes = proposal["assignment_changes"]
            emitted = list(schema_opportunities(family, proposal["schema_changes"]))
            packet = packets[f"induct_{arm}"]
            packet["opportunities"].extend(emitted)
            for change in changes:
                packet["assignments"].extend(assignment_rows(family, change["fact_key"], [change["after"]]))
            # Only repeat an assignment change's evidence when it differs from Extract.
            after = [dict(product_id=c["product_id"], value=c["after"]["value"], evidence=c["after"]["evidence"])
                     for c in changes]
            accepted = {canonical(a) for a in after}
            supplied = {canonical(a) for a in extracted["assignments"]}
            entry["arms"][arm] = dict(
                induct_input_sha256=digest(extracted), projection_id=proposal["projection_id"],
                filtered_other_value_assignments=other_values, assignments=extracted["assignments"],
                conflicts=extracted["conflicts"], blocked=blocked_audit(proposal["blocked"]),
                blocked_reasons=dict(Counter(r["reason"] for r in proposal["blocked"])),
                schema_changes=proposal["schema_changes"], emitted_opportunities=emitted,
                assignment_change_count=len(changes),
                projection_only_assignments=[json.loads(s) for s in sorted(accepted - supplied)],
                extract_only_assignments=[json.loads(s) for s in sorted(supplied - accepted)])
        audit.append(entry)
    return expected, packets, audit


def metrics(expected, packets, products):
    results = {}
    for stage, packet in packets.items():
        report = score(expected, packet, [], products, bootstrap_samples=0)
        result = dict(assignments=report["assignments"], exact_span_assignments=report["exact_evidence"]["assignments"],
                      assignment_evidence=report["evidence"]["assignments"])
        if stage.startswith("induct_"):
            result["opportunities"] = report["opportunities"]
        results[stage] = result
    # Compare identities of actual output rows, so equal counts cannot hide replacements.
    results["induct_output_difference"] = {}
    for field in ("assignments", "opportunities"):
        oracle, parser = ({canonical(row) for row in packets[f"induct_{arm}"][field]} for arm in ARMS)
        results["induct_output_difference"][field] = dict(
            oracle_only=len(oracle - parser), parser_only=len(parser - oracle), shared=len(oracle & parser))
    return results


def projection_audit(cases):
    results = {}
    for arm in ARMS:
        reasons, distinct = Counter(), set()
        for case in cases:
            data = case["arms"][arm]
            reasons.update(data["blocked_reasons"])
            for conflict in data["conflicts"]:
                candidate = case["candidate"]
                distinct.add((candidate["family"], candidate["key"], conflict["product_id"]))
        results[arm] = dict(blocked_by_reason=dict(reasons), distinct_conflicting_sku_facts=len(distinct))
    return results


def study():
    inputs, hashes = load_public_inputs()
    pooled_gold, pooled_packets, products = defaultdict(list), defaultdict(lambda: defaultdict(list)), []
    domains, audit = {}, {}
    for domain in DOMAINS:
        corpus = inputs[domain]
        gold, packets, audit[domain] = measure_domain(domain, corpus)
        rows = corpus["products.jsonl"]
        domains[domain] = dict(metrics(gold, packets, rows), projection_audit=projection_audit(audit[domain]))
        products.extend(rows)
        for field, records in gold.items():
            pooled_gold[field].extend(records)
        for stage, packet in packets.items():
            for field, records in packet.items():
                pooled_packets[stage][field].extend(records)
    code = {p: sha256((ROOT / p).read_text(encoding="utf-8").encode()).hexdigest() for p in SOURCE_FILES}
    all_cases = [case for cases in audit.values() for case in cases]
    return dict(
        scope="fixed oracle candidates, exhaustive same-family text sources, public synthetic development split",
        dev_sha256=DEV_SHA, dev_file_sha256=hashes, code_sha256_lf=code, live_calls=0,
        live_extract_status={k: "unmeasured; awaiting keyed baseline HTTP" for k in ("direct_json", "langextract")},
        cases=len(all_cases), source_exposures_per_arm=sum(len(c["source_ids"]) for c in all_cases),
        native_projection_unsupported_kinds={"derivable": sum(c["oracle_kind"] == "derivable" for c in all_cases)},
        domains=domains, pooled=dict(metrics(pooled_gold, pooled_packets, products),
                                     projection_audit=projection_audit(all_cases)), audit=audit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="compare against the saved measurement without writing")
    args = parser.parse_args()
    result = study()
    if args.check:
        if json.loads(args.output.read_text(encoding="utf-8")) != result:
            raise SystemExit("Measurement differs from saved result")
        print("Verified saved development stage measurement")
    else:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(args.output)


if __name__ == "__main__":
    main()
