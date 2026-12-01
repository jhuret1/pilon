"""Fast checks of dev retrieval measurement without model weights, torch or network."""

import json

import pytest

from experiments.retrieval_study import SharedEncoder, make_cases, passage_vectors, rank_cases, score_ranks


def source(rid, text, family="cups"):
    return dict(id=rid, text=text, family=family, category="toy", role="catalog",
                asset_type="text", source="manufacturer", product_id=rid)


def fact(row, value):
    return dict(record_id=row["id"], product_id=row["id"], family=row["family"], key="material",
                value=value, start=0, end=len(row["text"]), quote=row["text"])


def test_missing_value_requires_matching_proof_and_ignores_outside_family():
    docs = [source("a", "Material: wood"), source("b", "Material: steel"), source("u", "No details"),
            source("outside", "Material: wood", "pans")]
    docs[2]["extractions"] = ["oracle-only decoy"]
    facts = [fact(docs[0], "wood"), fact(docs[1], "steel"), fact(docs[3], "wood")]
    opportunity = dict(family="cups", key="material", kind="missing_value", value="wood")
    corpus = {"products.jsonl": docs, "catalog-facts.jsonl": facts,
              "expected.json": {"opportunities": [opportunity], "assignments": facts[:1]},
              "model.json": {"category": "toy", "facets": [
                  dict(key="material", label="Composition", scopes=["cups"], aliases=["secret synonym"])]}}
    (case,), families = make_cases("toy", corpus)
    assert case["candidate"] == dict(category="toy", family="cups", key="material", label="Composition",
                                     aliases=["wood"])
    assert case["source_ids"] == ["a", "b", "u"]
    assert case["relevant_ids"] == ["a"]
    assert case["other_value_ids"] == ["b"]
    assert case["unjudged_ids"] == ["u"]
    assert all("extractions" not in row for row in families["cups"])
    ranks = rank_cases([case], families, "lexical", None)
    assert [r["record_id"] for r in ranks[case["query_id"]]] == ["a", "b"]
    case["rankings"] = {"lexical": ranks[case["query_id"]]}
    metric = score_ranks([case], "lexical")
    assert metric["returned"] == 2 and metric["precision_at_k"] == .2 and metric["recall_at_k"] == 1
    corpus["expected.json"]["assignments"] = facts
    with pytest.raises(ValueError, match="oracles disagree"):
        make_cases("toy", corpus)


class ToyEncoder:
    passage_prefix, query_prefix = "p: ", "q: "

    def __init__(self):
        self.batches = []

    def encode_many(self, texts):
        self.batches.append(list(texts))
        return [[len(t), 1] for t in self.batches[-1]]


def test_shared_passage_cache_model_identity_and_query_reuse(tmp_path):
    backend = ToyEncoder()
    docs = [source("a", "Cup"), source("b", "Plate")]
    identity = {"corpus": "stable", "model": "m1"}
    vectors, state = passage_vectors(tmp_path, identity, backend, docs)
    assert state == "encoded"
    assert passage_vectors(tmp_path, identity, backend, docs) == (vectors, "disk_hit")
    assert backend.batches == [["p: Cup", "p: Plate"]]
    cache = SharedEncoder(backend, vectors)
    assert cache.encode_many(["q: material", "p: Cup"]) == cache.encode_many(["q: material", "p: Cup"])
    assert backend.batches[-1] == ["q: material"] and len(backend.batches) == 2
    assert passage_vectors(tmp_path, dict(identity, model="m2"), backend, docs)[1] == "encoded"
    with pytest.raises(ValueError, match="passage cache"):
        passage_vectors(tmp_path, identity, backend, [source("b", "Changed")])
    for path in tmp_path.glob("*.json"):
        contents = json.loads(path.read_text())
        contents["vectors"]["a"] = [42]
        path.write_text(json.dumps(contents))
    with pytest.raises(ValueError, match="passage cache"):
        passage_vectors(tmp_path, identity, backend, docs)
