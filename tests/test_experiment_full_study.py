"""Blind full cohorts, custody and spending gates exercised on invented records."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import json

import pytest

from experiments import campaign, custody, full_dev_score, full_study as study, manifest
from experiments.authoring import load, save
from experiments.corpus import dump_lines


def test_replayed_b1_validation_failure_stays_in_cohort():
    packet = dict(criteria=[], opportunities=[], assignments=[], errors=[
        dict(variant="B1", stage="b1_single_pass", request_id="q1", reason="ValueError")])
    replies = [dict(stage="b1_single_pass")]
    study.complete(packet, ["q1"], "B1", replies)
    with pytest.raises(ValueError):
        study.complete(packet, ["q1"], "B1", [])
    packet["errors"].clear()
    with pytest.raises(ValueError):
        study.complete(packet, ["q1"], "B1", replies)


@pytest.fixture
def toy(tmp_path, monkeypatch):
    base = tmp_path / "study"
    monkeypatch.setattr(manifest, "PROTOCOL", base / "protocol.json")
    monkeypatch.setattr(manifest, "MANIFEST", base / "manifest.json")
    monkeypatch.setattr(custody, "MANIFEST", manifest.MANIFEST)
    monkeypatch.setattr(manifest, "DEV", base / "dev")
    monkeypatch.setattr(campaign, "CAMPAIGN_LEDGER", base / "central.sqlite3")
    save(manifest.PROTOCOL, dict(seed=17, pilot=dict(requests_per_domain=10), uncertainty=dict(paired_bootstrap_draws=1)))
    frozen = {"domains": {}, "protocol_sha256": manifest.digest(manifest.PROTOCOL)}
    for domain in study.DOMAINS:
        frozen["domains"][domain] = {}
        for split, count in (("dev", 100), ("test", 200)):
            path = base / split / domain
            families = ["cups-" + split, "pots-" + split]
            save(path / "model.json", dict(categories=families, category=domain, facets=[], assignments=[]))
            rows = [dict(id=f"{domain}-{split}-{i}", family=families[i % 2], query_class=families[i % 2],
                         text=f"how {i}?", category=domain, role="demand", source="chat") for i in range(count)]
            dump_lines(path / "requests.jsonl", rows)
            dump_lines(path / "products.jsonl", [dict(id=f+"-doc", product_id=f, family=f, category=domain, role="catalog",
                                                       text="manual") for f in families])
            if split == "dev":
                dump_lines(path / "catalog-facts.jsonl", [])
                save(path / "expected.json", dict(criteria=[dict(request_id=r["id"], family=r["family"], kind="unresolved",
                     key="", value="", quote=r["text"], start=0, end=len(r["text"])) for r in rows], opportunities=[]))
                frozen["domains"][domain][split] = manifest.inventory(path)
            else:
                frozen["domains"][domain][split] = dict(counts=dict(requests=count, product_records=2),
                                                        hashes={f: manifest.digest(path/f) for f in manifest.VISIBLE})
    save(manifest.MANIFEST, frozen)
    for arm, phase, size in (("B0", "dev", 100), ("B1", "pilot", 10)):
        runs = []
        for d in study.DOMAINS:
            requests = campaign.read_lines(manifest.DEV / d / "requests.jsonl")
            sample = campaign.select_requests(requests, d, phase, load(manifest.PROTOCOL))
            runs.append(dict(variant=arm, phase=phase, split="dev", regime="common", case_ids=[r["id"] for r in sample],
                             metrics=dict(coverage=dict(requests=size)), domain=d, replay_verified=True,
                             protocol_sha256=frozen["protocol_sha256"]))
        save(base / (arm + "-ref.json"), dict(measured_runs=runs))
    assert study.main(["export-dev", "--out", str(base / "visible")]) == 0
    return base


def select(toy, arm, adaptive=False):
    path = toy / (arm + ("-adaptive" if adaptive else "") + ".json")
    argv = ["select", "--arm", arm, "--dev-report", str(toy / (arm + "-ref.json")), "--out", str(path)]
    if arm != "B0":
        argv.extend(["--model", "toy/m", "--provider", "p", "--max-output-tokens", "4096"])
    assert study.main(argv + (["--adaptive"] if adaptive else [])) == 0
    return str(path)


def test_manifest_plan_and_exact_exports(toy):
    for split, count in (("dev", 300), ("heldout", 600)):
        result = study.action(study.parser().parse_args(["plan", "--split", split, "--arm", "B0", "--arm", "P0"]))
        assert result["paired"] and result["cases_per_arm"] == count and result["provider_calls"] == 0
        assert not result["visible_export_verified"]
    assert study.main(["plan", "--split", "dev", "--inputs", str(manifest.DEV)]) == 1
    assert study.main(["plan", "--split", "dev", "--inputs", str(toy / "test")]) == 1
    altered = toy / "visible/diy/requests.jsonl"
    altered.write_bytes(altered.read_bytes().replace(b"how ", b"why "))
    assert study.main(["plan", "--split", "dev", "--inputs", str(toy / "visible")]) == 1
    assert not campaign.CAMPAIGN_LEDGER.exists()


def test_full_b0_lock_replay_and_dev_only_evaluation(toy, monkeypatch):
    selection = select(toy, "B0")
    monkeypatch.setattr(campaign, "credentials", lambda *a: pytest.fail("B0 opened credentials"))
    for split, name, size in (("dev", "visible", 300), ("heldout", "test", 600)):
        dest = toy / ("output-" + split)
        argv = ["predict", "--split", split, "--selection", selection, "--inputs", str(toy/name),
                "--out", str(dest), "--cache-mode", "warm"]
        assert study.main(argv) == 0
        assert study.main([*argv, "--resume"]) == 0
        lock = load(dest / "B0/predictions.lock.json")
        assert lock["selection"]["split"] == ("test" if split == "heldout" else "dev")
        assert set(lock["selection"]["visible_sha256"]) == set(study.DOMAINS)
        assert sum(len(load(dest/"B0"/(d+".json"))["case_ids"]) for d in study.DOMAINS) == size
        assert full_dev_score.main(["--study", str(dest), "--out", str(toy / ("eval-" + split))]) == (0 if split == "dev" else 1)
    scored = load(toy / "eval-dev/scored.json")
    assert all(r["replay_verified"] and r["metrics"]["coverage"]["requests_with_rows"] == 100 for r in scored)
    assert not campaign.CAMPAIGN_LEDGER.exists()
    path = toy / "output-dev/B0/diy.json"
    packet = load(path)
    packet["criteria"] = []
    save(path, packet)
    assert full_dev_score.main(["--study", str(toy/"output-dev"), "--out", str(toy/"bad")]) == 1


def test_partial_or_mismatched_cases_never_lock(toy, monkeypatch):
    selection = select(toy, "B0")
    orig = study.run_variant
    def incomplete(*args, **kwargs):
        packet = orig(*args, **kwargs)
        if kwargs["requests"][0]["category"] == "fashion":
            packet["criteria"].pop()
        return packet
    monkeypatch.setattr(study, "run_variant", incomplete)
    dest = toy / "partial"
    argv = ["predict", "--split", "dev", "--inputs", str(toy/"visible"), "--out", str(dest),
            "--selection", selection, "--cache-mode", "warm"]
    assert study.main(argv) == 1
    assert not (dest/"B0/predictions.lock.json").exists()
    assert any(load(p)["status"] == "failed" for p in (dest/"B0/attempts").iterdir())
    monkeypatch.setattr(study, "run_variant", orig)
    assert study.main([*argv, "--resume"]) == 0
    assert len(list((dest/"B0/attempts").glob("diy-*.json"))) == 1
    assert len(list((dest/"B0/attempts").glob("fashion-*.json"))) == 2


def test_missing_pilot_and_unselected_paid_holdout_block_before_provider(toy):
    sel = select(toy, "B1")
    args = ["predict", "--split", "dev", "--inputs", str(toy/"visible"), "--selection", sel, "--out", str(toy/"blocked")]
    assert study.main(args) == 1
    assert study.main([*args, "--execute"]) == 1
    campaign.RunLedger(campaign.CAMPAIGN_LEDGER, 7)
    assert study.main([*args, "--execute"]) == 1
    assert study.main(["plan", "--split", "heldout", "--selection", sel]) == 1
    assert not (toy/"blocked").exists()


class FixtureTransport:
    def __init__(self):
        self.posts, self.truncate = [], False
        self.always_truncate = None

    def __call__(self, request, timeout):
        if request.get_method() == "GET":
            endpoint = dict(tag="p", provider_name="p", context_length=81920, max_completion_tokens=16384,
                            supported_parameters=["structured_outputs", "max_tokens", "temperature"],
                            pricing=dict(prompt="0.0000001", completion="0.000001"))
            return 200, json.dumps(dict(data=dict(id="toy/m", canonical_slug="toy/m", endpoints=[endpoint]))).encode()
        body = json.loads(request.data)
        row = json.loads(body["messages"][1]["content"])["request"]
        self.posts.append(row["id"])
        truncate = self.truncate and len(self.posts) == 1 or row["id"] == self.always_truncate
        answer = dict(criteria=[dict(kind="unresolved", key="", value="", quote=row["text"], start=0, end=len(row["text"]))],
                      opportunities=[], assignments=[])
        tokens = json.loads(request.data)["max_tokens"] if truncate else 1
        response = dict(model="toy/m", provider="p", usage=dict(is_byok=False, prompt_tokens=1, completion_tokens=tokens,
            cost=str(Decimal("0.0000001") + tokens * Decimal("0.000001"))),
            choices=[dict(finish_reason="length" if truncate else "stop", message=dict(content=json.dumps(answer)))])
        return 200, json.dumps(response).encode()


@pytest.mark.parametrize("adaptive", [False, True])
def test_verified_pilot_and_funded_paired_prediction(toy, monkeypatch, adaptive):
    from experiments import budget, resumable_pilot
    fake = FixtureTransport()
    fake.truncate = adaptive
    monkeypatch.setattr(budget, "_transport", fake)
    monkeypatch.setenv(campaign.KEY, "invented-fixture")
    pilot = toy / "paid-pilot"
    pilot_args = ["run", "--arm", "B1", "--scope", "pilot", "--model", "toy/m", "--provider", "p", "--execute",
                  "--max-output-tokens", "4096", "--out", str(pilot), "--cache-mode", "warm"]
    assert (resumable_pilot.main if adaptive else campaign.main)(pilot_args) == 0
    assert len(fake.posts) == 30 + int(adaptive)
    b0, b1 = select(toy, "B0"), select(toy, "B1", adaptive)
    common = ["--split", "dev", "--selection", b0, "--selection", b1, "--inputs", str(toy/"visible"),
              "--pilot-run", str(pilot), "--ledger", str(campaign.CAMPAIGN_LEDGER)]
    forecast = study.action(study.parser().parse_args(["plan", *common]))
    expected = Decimal("0.0000011") * 300 + (Decimal("0.0040961") * 10 if adaptive else 0)
    assert Decimal(str(forecast["projected_usd_by_arm"]["B1"])) == expected
    assert len(fake.posts) == 30 + int(adaptive)
    dest = toy / "paired"
    if adaptive:
        fake.always_truncate = next(row["id"] for row in campaign.read_lines(toy/"visible/diy/requests.jsonl")
                                    if row["id"] not in fake.posts)
    assert study.main(["predict", *common, "--execute", "--cache-mode", "warm", "--out", str(dest)]) == 0
    assert len(set(fake.posts)) == 300
    assert set(load(dest/"study.json")["locks"]) == {"B0", "B1"}
    assert full_dev_score.main(["--study", str(dest), "--out", str(toy/"scored")]) == 0
    rows = load(toy/"scored/scored.json")
    assert len(rows) == 6 and all(len(r["case_ids"]) == 100 for r in rows)
    if adaptive:
        failed = load(dest/"B1/diy.json")["errors"]
        assert [(r["request_id"], r["reason"]) for r in failed] == [(fake.always_truncate, "OutputLimitExhausted")]
        assert fake.posts.count(fake.always_truncate) == 2
    sidecar = pilot / "adaptive-policy.json" if adaptive else pilot / "diy.raw.json"
    sidecar.write_bytes(sidecar.read_bytes() + b"\n")
    assert study.main(["plan", *common]) == 1
