"""Materialize independent product facts and customer intents into experimental strata.

Designer inputs and evaluator outputs belong in the custodian's directory. The
prediction interface is limited to model.json, products.jsonl and requests.jsonl.
"""
import json
import random
from collections import defaultdict
from pathlib import Path

from .authoring import load, save, token


DOMAINS = ("diy", "fashion", "maison")
SEED = 20261201


def dump_lines(path, rows):
    with path.open("w", encoding="utf-8", newline="\n") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def materialize_expected(criteria, catalog_facts):
    """Derive a scoped expected diff from supported facts before scoring any arm."""
    demand = {(c["family"], c["key"], c["kind"],
               c["value"] if c["kind"] == "missing_value" else "")
              for c in criteria if c["kind"] in {"missing_attribute", "missing_value", "derivable"}}
    opportunities, assignments = set(), []
    for fact in catalog_facts:
        for family, key, kind, value in demand:
            if (family, key) != (fact["family"], fact["key"]):
                continue
            if kind == "missing_value" and fact["value"] != value:
                continue
            opportunities.add((family, key, kind, value))
            assignments.append(fact)
            break
    fields = ("family", "key", "kind", "value")
    return {"criteria": criteria, "opportunities": [dict(zip(fields, row)) for row in sorted(opportunities)],
            "assignments": assignments, "errors": []}


def _family_slots(families, total):
    return [families[i % len(families)] for i in range(total)]


def _visible_model(domain, families):
    facets = []
    for family in families:
        for attr in family["attributes"]:
            raw = attr["visibility"]
            if raw in ("present", "missing_value"):
                shown = dict(key=attr["key"], label=attr["label"], aliases=attr["aliases"],
                             values=attr["visible_values"], definition=attr["label"])
            elif raw == "derivable":
                basis = attr["basis"]
                shown = {k: basis[k] for k in ("key", "label", "values")}
                shown.update(aliases=[], definition=basis["label"])
            else:
                continue
            facets.append(dict(**shown, values_status="observed_not_exhaustive", scopes=[family["id"]]))
    return dict(category=domain, version="experiment-v3", synthetic=True, assessment_scope="schema_only",
                demand_unit="sampled_queries", observation_period="synthetic",
                categories=[f["id"] for f in families],
                category_labels={f["id"]: f["label"] for f in families}, facets=facets, assignments=[])


def _kind(attr, value):
    label = attr["visibility"]
    if label == "present" or (label == "missing_value" and value in attr["visible_values"]):
        return "covered"
    return label


def _products(domain, families, split, count):
    products, evidence = [], []
    rng = random.Random(token(SEED, domain, split, "facts"))
    for index, family in enumerate(_family_slots(families, count)):
        sku = token(domain, split, "sku", index)
        serial = index // len(families)
        record = dict(id="doc-" + sku, product_id=sku, family=family["id"], category=domain,
                      source="manufacturer", role="catalog", asset_type="text")
        # Select facts, omissions and conflicting statements before realizing prose.
        facts = []
        for i, a in enumerate(family["attributes"]):
            v = a["values"][(serial + i) % len(a["values"])]
            state = (serial + i * 3) % 13
            facts.append((a, v, state))
        lines, conflicting, spans = [family["label"] + " " + sku[:5]], [], []
        for a, v, state in facts:
            if state == 0:
                continue
            basis = a.get("basis") if a["visibility"] == "derivable" else None
            if state % 2:
                text = (basis["label"] + ": " + basis["by_value"][v] if basis else a["label"] + ": " + v)
            else:
                text = rng.choice(a["evidence_phrases"][v])
            start = sum(len(s) + 1 for s in lines)
            lines.append(text)
            if state == 1 and len(a["values"]) > 1:
                other = next(x for x in a["values"] if x != v)
                conflicting.append(rng.choice(a["evidence_phrases"][other]))
            else:
                spans.append(dict(family=family["id"], key=a["key"], value=v, product_id=sku,
                                  record_id=record["id"], start=start, end=start + len(text), quote=text))
        products.append(dict(record, text="\n".join(lines)))
        evidence.extend(spans)
        if conflicting:
            products.append(dict(record, id="supplier-" + sku, source="supplier", text="\n".join(conflicting)))
    return products, evidence


def _request_plans(domain, families, split, count):
    rng = random.Random(token(SEED, domain, split, "intents"))
    decks = {}
    seen = defaultdict(int)
    for f in families:
        choices = [(a, v) for a in f["attributes"] for v in a["values"]]
        rng.shuffle(choices)
        decks[f["id"]] = choices
    plans = []
    for i, family in enumerate(_family_slots(families, count)):
        fid = family["id"]
        local = seen[fid]
        seen[fid] += 1
        choices = decks[fid]
        selected = [choices[local % len(choices)]]
        if local % 13 == 12:
            selected = []
        elif local % 3 != 0:
            alternatives = [c for c in choices if c[0]["key"] != selected[0][0]["key"]]
            selected.append(rng.choice(alternatives))
        plans.append((family, selected))
    return plans


def build_split(blueprint, wording, split, output):
    domain = blueprint["domain"]
    families = sorted(blueprint["families"], key=lambda f: token(SEED, domain, f["id"]))
    cut = max(2, len(families) * 2 // 5)
    families = families[:cut] if split == "dev" else families[cut:]
    output.mkdir(parents=True, exist_ok=True)
    model = _visible_model(domain, families)
    # Freeze all oracle choices before assembling customer surface text.
    products, facts = _products(domain, families, split, 40 if split == "dev" else 60)
    plans = _request_plans(domain, families, split, 100 if split == "dev" else 200)
    lang = blueprint["language"]
    rng = random.Random(token(SEED, domain, split, "realization"))
    requests, criteria = [], []
    seen_text = set()
    ambiguous_pool = blueprint["ambiguous"][::2 if split == "dev" else 1]
    if split == "test":
        ambiguous_pool = blueprint["ambiguous"][1::2]
    formats = (["{f} — {q}", "{q} ({f})", "{f} : {q}", "{q} | {f}"] if lang == "fr"
               else ["{f} — {q}", "{q} ({f})", "{f}: {q}", "{q} | {f}"])
    for i, (family, selection) in enumerate(plans):
        rid = "q-" + token(domain, split, i)
        bits = []
        options = [wording[token(domain, family["id"], a["key"], v)] for a, v in selection]
        if not options:
            options = [ambiguous_pool]
        for _attempt in range(500):
            bits = [rng.choice(option).strip() for option in options]
            combined = (" ; " if lang == "fr" else "; ").join(bits)
            text = rng.choice(formats).format(f=family["label"], q=combined)
            if text.casefold() not in seen_text:
                break
        else:
            raise ValueError(f"Too few distinct paraphrases for {domain}/{split}")
        seen_text.add(text.casefold())
        requests.append(dict(id=rid, family=family["id"], query_class=family["id"], category=domain,
                             source="chat" if i % 3 else "search", role="demand", count=1,
                             date="2026-09-15", text=text))
        cursor = 0
        for j, phrase in enumerate(bits):
            if selection:
                a, value = selection[j]
                key, kind = a["key"], _kind(a, value)
            else:
                key, value, kind = "", "", "unresolved"
            start = text.index(phrase, cursor)
            cursor = start + len(phrase)
            criteria.append(dict(request_id=rid, family=family["id"], key=key, value=value,
                                 kind=kind, start=start, end=cursor, quote=phrase))
    save(output / "model.json", model)
    dump_lines(output / "products.jsonl", products)
    dump_lines(output / "requests.jsonl", requests)
    save(output / "expected.json", materialize_expected(criteria, facts))
    dump_lines(output / "catalog-facts.jsonl", facts)
    return dict(requests=len(requests), products=len({p["product_id"] for p in products}),
                source_records=len(products), criteria=len(criteria), families=len(families))


def build(designs, writers, dev, private):
    counts = {}
    for domain in DOMAINS:
        blueprint = load(designs / domain / "domain.json")
        wording = load(writers / domain / "paraphrases.json")
        counts[domain] = {}
        for split, parent in (("dev", dev), ("test", private / "test")):
            counts[domain][split] = build_split(blueprint, wording, split, parent / domain)
        save(private / "silver" / (domain + ".json"),
             [dict(id="s-" + token(domain, i), text=text, domain=domain)
              for i, text in enumerate(blueprint["silver"])])
    return counts
