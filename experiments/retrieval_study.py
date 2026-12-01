"""Replayable retrieval-only diagnostic over frozen, public development inputs."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import sys
from tempfile import NamedTemporaryFile
from time import perf_counter, process_time

from .components import load_local_encoder, rank_catalog
from .scoring import retrieval_metrics


ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / "benchmarks/dev"
OUT = ROOT / "experiments/results/retrieval-dev"
MODEL = (Path.home() / ".cache/huggingface/hub/models--intfloat--multilingual-e5-small"
         / "snapshots/614241f622f53c4eeff9890bdc4f31cfecc418b3")
MODEL_SHA = "ce5aea491fdcec8d2775f0232959cb25017a5dcdb298c37f044b35d0f6fb5369"
# Hash of the four dev file digests per domain in manifests/corpus-v3.json.
# The evaluator never needs to open the cross-split manifest or private data.
DEV_SHA = "d1d820dcf7f14bf7e637254b22f08c5f5d33765dc05a6586af11b3aa43ff3598"
DOMAINS = ("diy", "fashion", "maison")
METHODS = ("lexical", "embedding", "hybrid")
K = 5


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def load_public_inputs():
    inputs, hashes = {}, {}
    for domain in DOMAINS:
        contents, file_hashes = {}, {}
        for name in ("model.json", "products.jsonl", "expected.json", "catalog-facts.jsonl"):
            blob = (DEV / domain / name).read_bytes()
            file_hashes[name] = sha256(blob).hexdigest()
            contents[name] = ([json.loads(line) for line in blob.splitlines()] if name.endswith(".jsonl")
                              else json.loads(blob))
        hashes[domain], inputs[domain] = file_hashes, contents
    if digest(hashes) != DEV_SHA:
        raise ValueError("Frozen public dev inputs have changed")
    return inputs, hashes


def make_cases(domain, corpus):
    """Provide rankers only visible text, routing metadata and the oracle candidate."""
    model, expected = corpus["model.json"], corpus["expected.json"]
    docs = corpus["products.jsonl"]
    by_id = {r["id"]: r for r in docs}
    if len(by_id) != len(docs) or model["category"] != domain:
        raise ValueError("Invalid catalog identity")
    families = defaultdict(list)
    for row in docs:
        if (row["category"] != domain or row["role"] != "catalog" or
                row["asset_type"] not in {"text", "document"} or not row["text"].strip()):
            raise ValueError("Development study expects supported text catalog assets")
        # Explicitly drop attached labels, annotations or any precomputed vectors.
        families[row["family"]].append({k: row[k] for k in (
            "id", "family", "product_id", "text", "category", "role", "source", "asset_type")})
    for rows in families.values():
        rows.sort(key=lambda r: r["id"])
    facets = {(f, facet["key"]): facet["label"] for facet in model["facets"] for f in facet["scopes"]}
    facts = defaultdict(list)
    for fact in corpus["catalog-facts.jsonl"]:
        doc = by_id[fact["record_id"]]
        start, end = fact["start"], fact["end"]
        if (doc["family"] != fact["family"] or doc["product_id"] != fact["product_id"] or
                not (0 <= start < end <= len(doc["text"])) or doc["text"][start:end] != fact["quote"]):
            raise ValueError("Invalid source proof in public catalog facts")
        facts[fact["family"], fact["key"]].append(fact)

    opportunities = expected["opportunities"]
    cases, positive_proofs = [], set()
    for op in opportunities:
        family, key, kind, value = (op[k] for k in ("family", "key", "kind", "value"))
        if kind not in {"missing_attribute", "missing_value", "derivable"} or bool(value) != (kind == "missing_value"):
            raise ValueError("Unsupported oracle candidate")
        label = facets.get((family, key), key.replace("_", " "))
        candidate = dict(key=key, label=label, category=domain, family=family,
                         aliases=[value] if kind == "missing_value" else [])
        matched, other = set(), set()
        for fact in facts[family, key]:
            if kind != "missing_value" or value == fact["value"]:
                matched.add(fact["record_id"])
                positive_proofs.add(canonical(fact))
            else:
                other.add(fact["record_id"])
        universe = [r["id"] for r in families[family]]
        case = dict(query_id=canonical([domain, family, key, kind, value]),
                    domain=domain, opportunity=op, candidate=candidate,
                    source_ids=universe, relevant_ids=sorted(matched), other_value_ids=sorted(other - matched),
                    unjudged_ids=sorted(set(universe) - matched - other))
        cases.append(case)
    if len({c["query_id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate oracle candidate")
    if positive_proofs != {canonical(f) for f in expected["assignments"]}:
        raise ValueError("Public assignment and catalog fact oracles disagree")
    return cases, families


def measured(fn, *args):
    wall, cpu = perf_counter(), process_time()
    result = fn(*args)
    return result, dict(wall_s=perf_counter() - wall, process_cpu_s=process_time() - cpu)


def passage_vectors(folder, identity, encoder, docs):
    """Cache prefixed document vectors by corpus, encoder contract and source ID."""
    path = folder / (digest(identity) + ".json")
    texts = {d["id"]: encoder.passage_prefix + d["text"] for d in docs}
    source_hashes = {rid: sha256(text.encode()).hexdigest() for rid, text in texts.items()}
    if path.exists():
        stored = json.loads(path.read_bytes())
        vectors = stored["vectors"]
        if (stored["identity"] != identity or stored["source_hashes"] != source_hashes or
                set(vectors) != set(texts) or digest(vectors) != stored["vectors_sha256"]):
            raise ValueError("Invalid frozen passage cache")
        state = "disk_hit"
    else:
        vectors = dict(zip(texts, encoder.encode_many(texts.values()), strict=True))
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", dir=folder, encoding="utf-8", delete=False) as tmp:
            json.dump(dict(identity=identity, source_hashes=source_hashes, vectors=vectors,
                           vectors_sha256=digest(vectors)), tmp, allow_nan=False)
        Path(tmp.name).replace(path)
        state = "encoded"
    return {text: vectors[rid] for rid, text in texts.items()}, state


class SharedEncoder:
    """Adapter for rank_catalog. Only unseen query texts can invoke the CPU model."""

    def __init__(self, encoder, passages):
        self.encoder = encoder
        self.query_prefix, self.passage_prefix = encoder.query_prefix, encoder.passage_prefix
        self.passages, self.queries = passages, {}

    def encode_many(self, texts):
        query, *passages = texts
        if not query.startswith(self.query_prefix):
            raise ValueError("Unexpected query prefix")
        if query not in self.queries:
            self.queries[query], = self.encoder.encode_many([query])
        return [self.queries[query], *(self.passages[p] for p in passages)]

    def __call__(self, text):
        return self.encode_many([text])[0]


def rank_cases(cases, families, method, encoder):
    ranks = {}
    for c in cases:
        candidate = c["candidate"]
        rows = rank_catalog(candidate, families[candidate["family"]], method=method, top_k=K, encoder=encoder)
        ranks[c["query_id"]] = [dict(record_id=r["record_id"], score=r["score"]) for r in rows]
    return ranks


def score_ranks(cases, method):
    expected, retrieved = {}, {}
    for case in cases:
        query = case["query_id"]
        entries = case["rankings"][method]
        ids = [r["record_id"] for r in entries]
        if (len(ids) > K or len(ids) != len(set(ids)) or not set(ids) <= set(case["source_ids"]) or
                any(not math.isfinite(r["score"]) for r in entries)):
            raise ValueError("Invalid retrieval ranking")
        expected[query], retrieved[query] = case["relevant_ids"], ids
    result = retrieval_metrics(expected, retrieved, k=K)
    result["returned"] = sum(len(v) for v in retrieved.values())
    return result


def scores(cases):
    return {d: {m: score_ranks([c for c in cases if d == "pooled" or c["domain"] == d], m)
                for m in METHODS} for d in (*DOMAINS, "pooled")}


def run(model_path, cache_dir, output):
    # Set before importing torch/transformers; the CLI always starts a fresh process.
    os.environ.update(OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", HF_HUB_OFFLINE="1",
                      TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    inputs, hashes = load_public_inputs()
    encoder, model_time = measured(load_local_encoder, model_path, MODEL_SHA)
    threads = encoder.torch.get_num_threads()
    if threads != 2:
        raise RuntimeError("CPU model must run with two intra-op threads")
    cache_info, arm_times, all_cases, counts = {}, {}, [], {}
    for domain, corpus in inputs.items():
        cases, families = make_cases(domain, corpus)
        docs = [r for f in sorted(families) for r in families[f]]
        identity = dict(dev_sha256=DEV_SHA, domain=domain, products_sha256=hashes[domain]["products.jsonl"],
                        encoder=encoder.contract, passage_prefix=encoder.passage_prefix)
        (vectors, first), first_time = measured(passage_vectors, cache_dir, identity, encoder, docs)
        (reloaded, second), reload_time = measured(passage_vectors, cache_dir, identity, encoder, docs)
        if second != "disk_hit" or reloaded != vectors:
            raise ValueError("Passage cache failed identical disk replay")
        cache_info[domain] = dict(first_state=first, first=first_time, verified_disk_reload=reload_time,
                                  source_ids=len(docs), unique_passage_texts=len(vectors))
        counts[domain] = dict(queries=len(cases), families=len(families), documents=len(docs),
                              products=len({r["product_id"] for r in docs}),
                              supplier_documents=sum(r["source"] == "supplier" for r in docs))
        shared = SharedEncoder(encoder, reloaded)
        arm_times[domain] = {}
        for method in METHODS:
            previous = len(shared.queries)
            ranks, first_time = measured(rank_cases, cases, families, method, shared)
            after = len(shared.queries)
            replay, warm_time = measured(rank_cases, cases, families, method, shared)
            if ranks != replay or len(shared.queries) != after:
                raise ValueError("Rank replay changed")
            arm_times[domain][method] = dict(first=first_time, repeat=warm_time, new_query_vectors=after - previous)
            for case in cases:
                case.setdefault("rankings", {})[method] = ranks[case["query_id"]]
        all_cases.extend(cases)
    output.mkdir(parents=True, exist_ok=True)
    raw = output / "rankings.jsonl"
    raw.write_text("".join(canonical(c) + "\n" for c in all_cases), encoding="utf-8", newline="\n")
    report = dict(split="public dev", diagnostic="oracle-candidate retrieval only", k=K, methods=list(METHODS),
                  dev_sha256=DEV_SHA, source_hashes=hashes, rankings_sha256=sha256(raw.read_bytes()).hexdigest(),
                  expected_ids_sha256=digest({c["query_id"]: c["relevant_ids"] for c in all_cases}),
                  model=encoder.contract, model_revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
                  python=sys.version.split()[0], system=platform.system(), machine=platform.machine(),
                  intraop_threads=threads, OMP_NUM_THREADS=2, MKL_NUM_THREADS=2,
                  network_calls=0, paid_usd=0, counts=counts, metrics=scores(all_cases),
                  model_verification_and_load=model_time, passage_index=cache_info, ranking_times=arm_times)
    write_json(output / "summary.json", report)
    return report


def replay(output):
    """Rebuild the public oracle, check persisted rankings and rescore without model dependencies."""
    inputs, hashes = load_public_inputs()
    report = json.loads((output / "summary.json").read_bytes())
    raw = (output / "rankings.jsonl").read_bytes()
    if (hashes != report["source_hashes"] or report["dev_sha256"] != DEV_SHA or
            sha256(raw).hexdigest() != report["rankings_sha256"] or report["k"] != K or
            report["methods"] != list(METHODS) or report["model"]["model_sha256"] != MODEL_SHA):
        raise ValueError("Retrieval study provenance mismatch")
    observed = [json.loads(line) for line in raw.splitlines()]
    gold = [c for d, corpus in inputs.items() for c in make_cases(d, corpus)[0]]
    for case, oracle in zip(observed, gold, strict=True):
        if ({k: v for k, v in case.items() if k != "rankings"} != oracle or
                set(case["rankings"]) != set(METHODS)):
            raise ValueError("Persisted oracle or ranking arms changed")
    if (scores(observed) != report["metrics"] or report["expected_ids_sha256"] !=
            digest({c["query_id"]: c["relevant_ids"] for c in gold})):
        raise ValueError("Persisted retrieval scores changed")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-path", type=Path, default=MODEL)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "runtime/retrieval-dev-v1")
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if not args.replay:
        run(args.model_path, args.cache_dir, args.output)
    result = replay(args.output)
    print(json.dumps(result["metrics"]["pooled"], indent=2))


if __name__ == "__main__":
    main()
