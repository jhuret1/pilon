"""Campaign contract tests use invented development rows and an offline transport."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import json

import pytest

from experiments import campaign, manifest
from experiments.authoring import load, save
from experiments.corpus import dump_lines


@pytest.fixture
def study(tmp_path, monkeypatch):
    root = tmp_path / "toy"
    protocol = dict(seed=19, pilot={"requests_per_domain": 10}, uncertainty={"paired_bootstrap_draws": 2})
    monkeypatch.setattr(manifest, "DEV", root / "dev")
    monkeypatch.setattr(manifest, "PROTOCOL", root / "protocol.json")
    monkeypatch.setattr(manifest, "MANIFEST", root / "manifest.json")
    monkeypatch.setattr(campaign, "CAMPAIGN_LEDGER", root / "shared.sqlite3")
    monkeypatch.setattr(campaign, "RUNTIME", root / "runtime")
    save(manifest.PROTOCOL, protocol)
    frozen = dict(version=1, protocol_sha256=manifest.digest(manifest.PROTOCOL), domains={})
    for domain in campaign.DOMAINS:
        family_names = ["alpha", "beta", "gamma"]
        rows = [dict(id=f"{domain}-{i}", family=family_names[i % 3], category=domain, text=f"size {i}?",
                     role="demand", source="chat", query_class=family_names[i % 3]) for i in range(12)]
        directory = manifest.DEV / domain
        save(directory / "model.json", dict(categories=family_names, facets=[], assignments=[]))
        dump_lines(directory / "requests.jsonl", rows)
        dump_lines(directory / "products.jsonl", [dict(id=f"{f}-doc", product_id=f, family=f, category=domain,
                                                     role="catalog", text="manual") for f in family_names])
        dump_lines(directory / "catalog-facts.jsonl", [])
        criteria = [dict(request_id=r["id"], family=r["family"], kind="unresolved", key="", value="",
                         start=0, end=len(r["text"]), quote=r["text"]) for r in rows]
        save(directory / "expected.json", dict(criteria=criteria, opportunities=[], assignments=[], errors=[]))
        frozen["domains"][domain] = dict(dev=manifest.inventory(directory))
    save(manifest.MANIFEST, frozen)
    return root


def test_dry_run_selection_is_blind_balanced_and_shared(study, monkeypatch):
    for domain in campaign.DOMAINS:
        for name in ("catalog-facts.jsonl", "expected.json"):
            (manifest.DEV / domain / name).unlink()
    monkeypatch.setattr(campaign, "RunLedger", lambda *a, **k: pytest.fail("opened a ledger"))
    monkeypatch.setattr(campaign, "OpenRouterGateway", lambda *a, **k: pytest.fail("opened a gateway"))
    plan = campaign.dry_plan(campaign.parser().parse_args(["dry-run"]))
    assert plan["provider_calls"] == plan["billed_usd"] == 0
    assert set(plan["arms"]) == set(campaign.ARMS)
    assert {v["planned_requests"] for v in plan["arms"].values()} == {30}
    for domain, packet in plan["domains"].items():
        rows = campaign.read_lines(manifest.DEV / domain / "requests.jsonl")
        selected = campaign.select_requests(rows[::-1], domain, "pilot", load(manifest.PROTOCOL))
        assert packet["case_ids"] == [r["id"] for r in selected]
        assert sorted(Counter(r["family"] for r in selected).values()) == [3, 3, 4]
        assert campaign.select_requests(rows, domain, "pilot", load(manifest.PROTOCOL), True) == selected[:1]
    assert not campaign.CAMPAIGN_LEDGER.exists()


def test_b0_full_dev_replay_report_and_tamper_detection(study, monkeypatch, capsys):
    dest = study / "b0"
    monkeypatch.setattr(campaign, "credentials", lambda *a: pytest.fail("consulted credentials"))
    assert campaign.main(["verify"]) == 0
    assert campaign.main(["run", "--out", str(dest)]) == 0
    records = load(dest / "scored.json")
    assert sum(len(r["case_ids"]) for r in records) == 36
    assert all(r["replay_verified"] and r["usage"]["attempts"] == 0 and
               r["billing"]["billed_usd"] == 0 and r["stats"]["wall_seconds"] >= 0 for r in records)
    assert campaign.main(["replay", "--run-dir", str(dest)]) == 0
    assert campaign.main(["report", "--run-dir", str(dest), "--out", str(study / "report")]) == 0
    assert set(p.name for p in (study / "report").iterdir()) == {f"report.{s}" for s in ("md", "html", "csv", "json")}
    assert not campaign.CAMPAIGN_LEDGER.exists()
    path = dest / "diy.raw.json"
    raw = load(path)
    raw["prediction"]["criteria"] = []
    save(path, raw)
    assert campaign.main(["replay", "--run-dir", str(dest)]) == 1
    assert "checksum mismatch" in capsys.readouterr().err
    meta = load(dest / "run.json")
    meta["raw_sha256"]["diy"] = manifest.digest(path)
    save(dest / "run.json", meta)
    assert campaign.main(["replay", "--run-dir", str(dest)]) == 1
    assert "Replay prediction differs" in capsys.readouterr().err


def test_live_gates_and_secret_parser(study, monkeypatch, capsys):
    monkeypatch.delenv(campaign.KEY, raising=False)
    for extra in ([], ["--execute"], ["--execute", "--scope", "pilot"], [
            "--execute", "--scope", "pilot", "--model", "toy/m", "--provider", "toy", "--budget-usd", "7.001"]):
        assert campaign.main(["run", "--arm", "B1", *extra]) == 1
    path = study / "invented.env"
    path.write_text("OTHER_EXPERIMENT_VAR=extra\nOPENROUTER_API_KEY='invented-secret-001'\n", encoding="utf-8")
    with campaign.credentials(path):
        assert campaign.os.environ[campaign.KEY] == "invented-secret-001"
        assert "OTHER_EXPERIMENT_VAR" not in campaign.os.environ
    assert campaign.KEY not in campaign.os.environ
    path.write_text("export OPENROUTER_API_KEY=unusable\n", encoding="utf-8")
    with pytest.raises(ValueError):
        with campaign.credentials(path):
            pytest.fail("accepted an inexact key line")
    assert "invented-secret-001" not in repr(capsys.readouterr())
    assert not campaign.CAMPAIGN_LEDGER.exists()


def test_paid_receipts_and_warm_hits_belong_to_their_caller(study):
    a = campaign.RunLedger(campaign.CAMPAIGN_LEDGER, 7)
    b = campaign.RunLedger(campaign.CAMPAIGN_LEDGER, 7)
    one, _ = a._reserve("a", "s", "cold", 100, {})
    two, _ = b._reserve("b", "s", "cold", 100, {})
    b._finish(two, Decimal("0.000000010"), (1, 2, 0), .1, {"ok": 2}, None, None)
    a._finish(one, Decimal("0.000000020"), (2, 2, None), .2, {"ok": 1}, None, None)
    assert b._warm_hit("a", "s") == {"ok": 1}
    assert a._reserve("b", "s", "warm", 100, {}) == (None, {"ok": 2})
    assert [r["id"] for r in a.owned_receipts()] == [one]
    assert [r["id"] for r in b.owned_receipts()] == [two]
    assert a.hits == [{"stage": "s", "cache_key": "b"}]
    assert b.hits == [{"stage": "s", "cache_key": "a"}]
    assert campaign.accounting(a.owned_receipts(), a.hits)[0]["billed_usd"] == 0.000000020
    assert campaign.accounting(b.owned_receipts(), b.hits)[0]["billed_usd"] == 0.000000010


def test_run_b1_envelopes_and_offline_replay(study, monkeypatch):
    from experiments import budget
    monkeypatch.setenv(campaign.KEY, "dummy-fixture")
    posts = []

    def transport(request, timeout):
        if request.get_method() == "GET":
            endpoint = dict(tag="p", provider_name="p", context_length=8000, max_completion_tokens=1024,
                            supported_parameters=["structured_outputs", "max_tokens", "temperature"],
                            pricing=dict(prompt="0.0000001", completion="0.000001"))
            info = dict(id="toy/m", canonical_slug="toy/m", endpoints=[endpoint])
            return 200, json.dumps({"data": info}).encode()
        body = json.loads(request.data)
        packet = json.loads(body["messages"][1]["content"])
        row = packet["request"]
        posts.append(packet)
        assert {p["family"] for p in packet["products"]} == {row["family"]}
        assert len(packet["products"]) == 1
        reply = dict(criteria=[dict(kind="unresolved", key="", value="", quote=row["text"], start=0, end=len(row["text"]))],
                     assignments=[], opportunities=[])
        resp = dict(model="toy/m", provider="p", usage=dict(is_byok=False, prompt_tokens=1, completion_tokens=1,
                                                             cost=.0000011),
                    choices=[dict(finish_reason="stop", message=dict(content=json.dumps(reply)))])
        return 200, json.dumps(resp).encode()

    monkeypatch.setattr(budget, "_transport", transport)
    args = ["run", "--arm", "B1", "--scope", "pilot", "--execute", "--model", "toy/m", "--provider", "p"]
    dest = study / "b1"
    assert campaign.main([*args, "--out", str(dest)]) == 0
    assert len(posts) == 30
    for r in load(dest / "scored.json"):
        assert len(r["case_ids"]) == r["usage"]["attempts"] == r["metrics"]["coverage"]["requests"] == 10
        assert r["usage"]["input_tokens"] == r["usage"]["output_tokens"] == 10
        assert r["billing"]["billed_usd"] == .000011
    warm = study / "warm"
    assert campaign.main([*args, "--cache-mode", "warm", "--out", str(warm)]) == 0
    assert len(posts) == 30
    assert all(r["usage"]["cache_hits"] == 10 and r["billing"]["billed_usd"] == 0 for r in load(warm / "scored.json"))
    monkeypatch.setattr(budget, "_transport", lambda *a: pytest.fail("replay attempted to access a provider"))
    assert campaign.main(["replay", "--run-dir", str(dest)]) == 0
    assert "dummy-fixture" not in "".join(p.read_text(encoding="utf-8") for p in dest.glob("*.json"))


def test_gateway_failure_stops_spending_and_excludes_run(study, monkeypatch, capsys):
    from experiments import budget
    monkeypatch.setenv(campaign.KEY, "dummy-fixture")
    calls = []

    def refuse(*args):
        calls.append(True)
        return 503, b"dummy-fixture"

    monkeypatch.setattr(budget, "_transport", refuse)
    dest = study / "failed"
    args = ["run", "--arm", "B1", "--scope", "pilot", "--execute", "--model", "toy/m", "--provider", "p", "--out", str(dest)]
    assert campaign.main(args) == 1
    assert calls == [True]
    assert load(dest / "run.json")["status"] == "failed"
    assert not (dest / "scored.json").exists()
    assert "dummy-fixture" not in capsys.readouterr().err
    assert campaign.main(["report", "--run-dir", str(dest)]) == 1


def test_replay_rejects_changed_stage_schema_and_unused_replies():
    tape = campaign.ChatTape(entries=[dict(stage="demo", request_sha256=manifest.identity(["demo", [], {"a": 1}]),
                                           response={"a": 2})])
    with pytest.raises(ValueError, match="unused"):
        tape.verify_complete()
    with pytest.raises(ValueError, match="mismatch"):
        tape("demo", [], {"a": 2})
    with pytest.raises(ValueError, match="mismatch"):
        tape.verify_complete()
