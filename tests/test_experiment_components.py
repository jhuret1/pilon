"""Synthetic component fixtures. No credential, remote model or study record is used."""
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from experiments import components as c
from pilon.facets.engine import Spec


CANDIDATE = {"key": "volume", "label": "Capacity", "definition": "Vessel volume", "aliases": ["Capacity"]}


def record(rid="d", text="🫙  café\nCapacity: ¼ L", **overrides):
    row = dict(id=rid, product_id=rid.upper(), category="vessels", family="cups", source="manual",
               role="catalog", text=text)
    return dict(row, **overrides)


def test_direct_exact_unicode_offsets_ambiguity_and_rejection_accounting():
    row = record(text="🫙  cafe\u0301\n¼ L | ¼ L")
    offset = row["text"].rindex("¼ L")
    correct = dict(quote="¼ L", value="¼ L", start=offset, end=offset + 3)
    bad = [dict(correct, quote="1/4 L"), dict(correct, start=True), dict(correct, record_id="x"),
           dict(correct, value=""), dict(correct, start=-1), dict(correct, end=offset+4)]
    calls = []

    def chat(stage, messages, schema):
        context = json.loads(messages[-1]["content"])
        calls.append((stage, context["source"]["id"]))
        assert context["text"] == row["text"]
        assert "start" in schema["properties"]["extractions"]["items"]["required"]
        return dict(extractions=[correct, *bad])

    out = c.extract_component(CANDIDATE, [row], method="direct", retrieval="exhaustive", chat=chat)
    assert calls == [("extract_direct", "d")]
    proof, = out["assignments"][0]["evidence"]
    assert (proof["quote"], proof["start"], proof["end"]) == ("¼ L", offset, offset + 3)
    assert out["component"]["accepted_claims"] == 1
    assert out["component"]["proposed_claims"] == 1 + len(bad)
    assert len(out["component"]["rejected"]) == len(bad)


@pytest.mark.parametrize("method", ["native", "direct", "langextract"])
def test_empty_and_out_of_scope_records_incur_zero_chat_calls(method):
    rows = [record(text="   "), record("x", role="demand"), record("y", asset_type="image"),
            record("z", family="plates"), record("doc", text="", asset_type="document")]
    candidate = dict(CANDIDATE, family="cups")
    out = c.extract_component(candidate, rows, method=method, retrieval="exhaustive",
                              chat=lambda *args: pytest.fail("unexpected call"))
    assert not out["assignments"] and out["component"]["ranked_ids"] == ["d"]
    assert out["unknown_products"] == ["D", "DOC", "Y"]
    assert {x["record_id"] for x in out["routing"]["excluded"]} == {"x", "z"}
    assert not c.extract_component(candidate, [], method=method, retrieval="exhaustive")["source_records"]


def lx_fixture(monkeypatch, geometry):
    """Run the real provider adapter with a minimal stand-in for the optional aligner."""
    factory = lambda **kwargs: SimpleNamespace(**kwargs)
    observed = {}

    def align(**kwargs):
        observed.update(kwargs)
        document, = kwargs["text_or_documents"]
        backend = kwargs["model"]
        scored, = list(backend.infer(["prompt for " + document.text]))
        raw = json.loads(scored[0].output)["extractions"]
        items = []
        for item, (quote, status, interval) in zip(raw, geometry):
            items.append(factory(extraction_class="claim", attributes=item["claim_attributes"],
                                 extraction_text=quote or item["claim"], alignment_status=factory(value=status),
                                 char_interval=None if interval is None else factory(start_pos=interval[0], end_pos=interval[1])))
        return [factory(document_id=document.document_id, text=document.text, extractions=items)]

    data = SimpleNamespace(Extraction=factory, Document=factory, ExampleData=factory)
    monkeypatch.setattr(c, "_langextract_api", lambda: (SimpleNamespace(extract=align, data=data), object, factory))
    monkeypatch.setattr(c.metadata, "version", lambda _: "fixture")
    return observed


def test_langextract_keeps_raw_model_quote_and_requires_exact_alignment(monkeypatch):
    row = record()
    text = row["text"]
    quote = "Capacity: ¼ L"
    span = text.index(quote), len(text)
    observed = lx_fixture(monkeypatch, [
        (None, "match_exact", span),
        (None, "match_fuzzy", span),
        (quote, "match_exact", span),  # Aligner silently changed raw proposal.
        (None, "match_exact", (span[0]-1, span[1])),
        (None, "match_exact", None),
        # A sixth claim is omitted entirely by the aligner.
    ])
    calls = []

    def chat(stage, messages, schema):
        calls.append((stage, messages, schema))
        return dict(extractions=[dict(claim=q, claim_attributes=dict(value=str(i))) for i, q in
                                 enumerate([quote, quote, "Capacity: 1/4 L", quote, quote, "omitted"])])

    rejected = []
    got = c.make_extractor("langextract", chat, rejected=rejected)(CANDIDATE, row)
    assert got == [Spec("volume", "0", *span)] and len(rejected) == 5
    assert all(r["record_id"] == row["id"] for r in rejected)
    assert [v[0] for v in calls] == ["extract_langextract"]
    assert observed["max_workers"] == observed["extraction_passes"] == 1
    assert not observed["resolver_params"]["enable_fuzzy_alignment"]


def test_langextract_package_offline_smoke_if_installed():
    pytest.importorskip("langextract")
    row = record(text="🫙 The vessel holds 250 mL.")
    quote = "holds 250 mL"
    calls = []

    def chat(stage, messages, schema):
        calls.append(stage)
        return dict(extractions=[{"claim": quote, "claim_attributes": {"value": "250 mL"}}])

    rejected = []
    result = c.make_extractor("langextract", chat, rejected=rejected)(CANDIDATE, row)
    start = row["text"].index(quote)
    assert calls == ["extract_langextract"] and rejected == []
    assert result == [Spec("volume", "250 mL", start, start + len(quote))]


def test_real_langextract_near_miss_and_empty_completion_if_installed():
    pytest.importorskip("langextract")
    row = record(text="The cup holds 250 mL.")
    for proposals in ([{"claim": "holds 251 mL", "claim_attributes": {"value": "251 mL"}}], []):
        rejected = []
        def fake(stage, messages, schema):
            return dict(extractions=proposals)
        assert c.make_extractor("langextract", fake, rejected=rejected)(CANDIDATE, row) == []
        assert len(rejected) == len(proposals)


def test_no_silent_fallback_or_conversion_of_provider_errors(monkeypatch):
    missing = lambda: (_ for _ in ()).throw(c.ComponentUnavailable("missing fixture"))
    monkeypatch.setattr(c, "_langextract_api", missing)
    with pytest.raises(c.ComponentUnavailable):
        c.make_extractor("langextract", lambda *args: pytest.fail("unexpected"))(CANDIDATE, record())
    with pytest.raises(c.ComponentUnavailable):
        c.make_extractor("direct")(CANDIDATE, record())
    with pytest.raises(c.ComponentUnavailable):
        c.rank_catalog(CANDIDATE, [record()], method="hybrid")
    with pytest.raises(ValueError, match="Malformed"):
        c.make_extractor("direct", lambda *args: {})(CANDIDATE, record())
    with pytest.raises(RuntimeError, match="reserved"):
        c.make_extractor("direct", lambda *args: (_ for _ in ()).throw(RuntimeError("reserved")))(CANDIDATE, record())


def test_lexical_scope_and_measured_conflicts_are_stable():
    rows = [record("b", "Capacity: ¼ L", product_id="X"), record("a", "Capacity: ½ L", product_id="X"),
            record("y", "Painted with fish"), record("z", "Capacity: 1 L", category="plates")]
    model = dict(category="vessels")
    original = deepcopy(rows)
    ranked = c.rank_catalog(CANDIDATE, rows, model, method="lexical", top_k=1)
    assert [r["record_id"] for r in ranked] == ["a"]
    out = c.extract_component(CANDIDATE, rows, model, method="native")
    assert [x["product_id"] for x in out["conflicts"]] == ["X"]
    assert out["unknown_products"] == ["Y"] and out["unanalysed_products"] == ["Y"]
    assert not out["assignments"] and rows == original
    assert [r["id"] for r in out["source_records"]] == ["a", "b"]


def test_ranking_only_uses_visible_text_and_frozen_encoder():
    row = record(text="Painted with fish", extractions=[{"attributes": {"label": "Capacity"}}],
                 embedding=[True], embedding_contract={"model": "unrelated"})
    assert c.rank_catalog(CANDIDATE, [row], method="lexical") == []
    assert c.rank_catalog(CANDIDATE, [row], method="embedding",
                          encoder=lambda _: [0.1, 0.3])[0]["record_id"] == row["id"]


def test_standalone_callback_and_native_aliases_share_the_catalog_contract():
    row = dict(id="d", product_id="p", category="vessels", text="Size: 1 L\nColor: Red")
    answer = {"extractions": [dict(value="1 L", quote="Size: 1 L", start=0, end=9)]}
    assert c.make_extractor("direct", lambda *args: answer)(CANDIDATE, row) == [Spec("volume", "1 L", 0, 9)]
    out = c.extract_component(CANDIDATE, [row], {"aliases": {"volume": ["size"]}}, method="native")
    assert out["component"]["accepted_claims"] == out["component"]["proposed_claims"] == 1
    assert out["assignments"][0]["value"] == "1 L"


def test_hybrid_fuses_lexical_and_dense_rankings_and_keeps_source_order_invariant():
    rows = [record("a", "Capacity: 1 L"), record("b", "It holds one liter"), record("c", "Plain blue")]
    def encode(text):
        return {"Capacity: 1 L": [0.2, 1.0], "It holds one liter": [1.0, 0.0],
                "Plain blue": [0.0, 1.0]}.get(text, [1.0, 0.0])

    assert [r["record_id"] for r in c.rank_catalog(CANDIDATE, rows, method="embedding", encoder=encode)] == ["b", "a", "c"]
    for docs in (rows, reversed(rows)):
        ranked = c.rank_catalog(CANDIDATE, docs, method="hybrid", encoder=encode, top_k=2)
        assert [x["record_id"] for x in ranked] == ["a", "b"]
    assert c.rank_catalog(CANDIDATE, rows, top_k=0) == []
    assert len(c.rank_catalog(CANDIDATE, rows, method="exhaustive", top_k=0)) == 3


def test_frozen_local_encoder_requires_content_hash_before_loading(tmp_path, monkeypatch):
    model = tmp_path / "encoder"
    model.mkdir()
    (model / "tokenizer.json").write_text('{"a":1}', encoding="utf-8")
    digest = c.local_model_digest(model)
    seen = []
    monkeypatch.setattr(c, "_FrozenEncoder", lambda path, sha: seen.append((path, sha)))
    c.load_local_encoder(model, digest)
    assert seen == [(str(model.resolve()), digest)]
    (model / "tokenizer.json").write_text("{}", encoding="utf-8")
    with pytest.raises(c.ComponentUnavailable, match="digest"):
        c.load_local_encoder(model, digest)
    with pytest.raises(c.ComponentUnavailable, match="local"):
        c.load_local_encoder("not-an-installed-model-id", digest)
