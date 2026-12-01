"""Verify exact experimental inputs independently of prediction code."""
import hashlib
import json
from pathlib import Path

from .authoring import load, save
from .corpus import DOMAINS, read_lines


ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / "benchmarks/dev"
PROTOCOL = ROOT / "experiments/protocol.json"
MANIFEST = ROOT / "experiments/manifests/corpus-v3.json"
FILES = ("model.json", "requests.jsonl", "products.jsonl", "catalog-facts.jsonl", "expected.json")
VISIBLE = FILES[:3]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(obj):
    msg = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(msg.encode()).hexdigest()


def inventory(directory):
    model = load(directory / "model.json")
    req = read_lines(directory / "requests.jsonl")
    docs = read_lines(directory / "products.jsonl")
    oracle = load(directory / "expected.json")
    req_by_id = {r["id"]: r for r in req}
    doc_by_id = {d["id"]: d for d in docs}
    if len(req_by_id) != len(req) or len(doc_by_id) != len(docs):
        raise ValueError("Nonunique source IDs")
    for row in oracle["criteria"]:
        src = req_by_id[row["request_id"]]
        if (row["family"] != src["family"] or not row["quote"] or
                src["text"][row["start"]:row["end"]] != row["quote"]):
            raise ValueError("Malformed frozen criterion")
    for row in read_lines(directory / "catalog-facts.jsonl"):
        src = doc_by_id[row["record_id"]]
        if ((row["family"], row["product_id"]) != (src["family"], src["product_id"]) or
                not row["quote"] or src["text"][row["start"]:row["end"]] != row["quote"]):
            raise ValueError("Malformed frozen product proof")
    return dict(hashes={f: digest(directory / f) for f in FILES},
                counts=dict(requests=len(req), products=len({d["product_id"] for d in docs}),
                            product_records=len(docs), criteria=len(oracle["criteria"]),
                            opportunities=len(oracle["opportunities"]), families=len(model["categories"])))


def freeze(private):
    if MANIFEST.exists():
        raise ValueError("A corpus manifest already exists. Verify it or version the study.")
    manifest = {"version": 1, "protocol_sha256": digest(PROTOCOL), "domains": {}}
    for d in DOMAINS:
        dev, test = DEV / d, private / "test" / d
        splits = dict(dev=inventory(dev), test=inventory(test))
        dm, tm = (load(p / "model.json") for p in (dev, test))
        if set(dm["categories"]) & set(tm["categories"]):
            raise ValueError("A family occurs in both splits")
        for fname, column in (("requests.jsonl", "text"), ("products.jsonl", "product_id")):
            left, right = ({r[column] for r in read_lines(p / fname)} for p in (dev, test))
            if left & right:
                raise ValueError("Repeated split input: " + fname)
        if ((splits["dev"]["counts"]["requests"], splits["test"]["counts"]["requests"]) != (100, 200)
                or sum(s["counts"]["products"] for s in splits.values()) != 100
                or sum(s["counts"]["opportunities"] for s in splits.values()) < 12):
            raise ValueError("Domain quota not satisfied: " + d)
        manifest["domains"][d] = splits
    save(MANIFEST, manifest)
    return manifest


def verify(private=None):
    data = load(MANIFEST)
    if data["protocol_sha256"] != digest(PROTOCOL):
        raise ValueError("Preregistered protocol changed")
    for domain in DOMAINS:
        paths = {"dev": DEV / domain}
        if private is not None:
            paths["test"] = private / "test" / domain
        for split, path in paths.items():
            if inventory(path) != data["domains"][domain][split]:
                raise ValueError(f"Frozen data mismatch: {domain}/{split}")
    return data
