"""Offline contract tests for the shared OpenRouter experiment gateway."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import threading

import pytest

from experiments.budget import BudgetExceeded, BudgetLedger, OpenRouterGateway, ProviderError


MODEL = "example/version-20260101"
TAG = "provider/standard"
MESSAGES = [{"role": "user", "content": "Compare café."}]
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
          "additionalProperties": False}


class Fake:
    def __init__(self):
        self.model = dict(id=MODEL, canonical_slug=MODEL)
        self.endpoint = dict(tag=TAG, provider_name="Provider", context_length=8000,
                             max_completion_tokens=1024, supported_parameters=[
                                 "structured_outputs", "max_tokens", "temperature"],
                             pricing=dict(prompt="0.00000020", completion="0.000001", request="0"))
        self.catalog = dict(id=MODEL, endpoints=[self.endpoint])
        self.response = dict(model=MODEL, provider="Provider",
                             usage=dict(cost=0.000025, is_byok=False, prompt_tokens=20, completion_tokens=21,
                                        completion_tokens_details=dict(reasoning_tokens=10)),
                             choices=[dict(finish_reason="stop", message=dict(content='{"ok":true}'))])
        self.network = []
        self.bodies = []
        self.on_chat = None

    def __call__(self, request, timeout):
        self.network.append(request.full_url)
        if request.get_method() == "GET":
            assert request.get_header("Authorization") is None
            data = self.catalog if request.full_url.endswith("/endpoints") else self.model
            return 200, json.dumps({"data": data}).encode()
        assert request.full_url == "https://openrouter.ai/api/v1/chat/completions"
        assert request.get_header("Authorization") == "Bearer fixture-key"
        self.bodies.append(json.loads(request.data))
        if self.on_chat:
            self.on_chat()
        return 200, json.dumps(self.response).encode()


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-key")
    return Fake()


def gateway(ledger, fake, **options):
    settings = dict(model=MODEL, provider=TAG, tier="cheap", source_hash="a"*64, prompt_version="v1",
                    max_output_tokens=100, transport=fake)
    return OpenRouterGateway(ledger, **dict(settings, **options))


def chat(gate, stage="extract"):
    return gate.chat(stage, MESSAGES, SCHEMA)


def test_cold_warm_and_telemetry(tmp_path, fake, monkeypatch):
    ledger = BudgetLedger(tmp_path/"budget.db")
    assert chat(gateway(ledger, fake, cache_mode="cold")) == {"ok": True}
    body = fake.bodies[0]
    assert body["provider"] == dict(only=[TAG], order=[TAG], allow_fallbacks=False, require_parameters=True,
                                    max_price=dict(prompt=0.25, completion=1, request=0))
    assert body["model"] == MODEL and body["response_format"]["json_schema"]["strict"]
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert chat(gateway(ledger, fake)) == {"ok": True}
    assert len(fake.network) == 3
    before = ledger.report()
    assert before["by_stage"]["extract"]["cache_hits"] == 1
    assert before["by_cache_mode"]["warm"]["billed_usd"] == 0
    assert before["by_cache_mode"]["cold"]["billed_usd"] == 0.000025
    assert before["unknown_cost_calls"] == 0 and before["billed_usd"] == 0.000025
    assert before["reasoning_tokens"] == 10 and before["output_tokens"] == 21
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-key")
    chat(gateway(ledger, fake, cache_mode="cold"))
    assert ledger.report()["cold_attempts"] == 2 and ledger.report()["retries"] == 0
    assert ledger.receipts()[0]["reserve_usd"] == 0.0021
    assert "fixture-key" not in repr(ledger.receipts())


def test_hash_covers_prompt_model_provider_settings_stage_and_sources(tmp_path, fake):
    ledger = BudgetLedger(tmp_path/"b.db")
    base = gateway(ledger, fake)
    chat(base)
    chat(gateway(ledger, fake, prompt_version="v2"))
    chat(gateway(ledger, fake, source_hash="b"*64))
    chat(gateway(ledger, fake, max_output_tokens=99))
    chat(gateway(ledger, fake, tier="strong"))
    chat(base, "lookup")
    base.chat("extract", [dict(role="user", content="Other")], SCHEMA)
    base.chat("extract", MESSAGES, dict(SCHEMA, description="Other"))
    fake.endpoint["tag"] = "provider/gpu"
    chat(gateway(ledger, fake, provider="provider/gpu"))
    other_model = "example/model-20260909"
    fake.endpoint["tag"] = TAG
    fake.model.update(id=other_model, canonical_slug=other_model)
    fake.catalog["id"] = other_model
    fake.response["model"] = other_model
    chat(gateway(ledger, fake, model=other_model))
    assert len({r["cache_key"] for r in ledger.receipts()}) == 10
    assert ledger.report()["cache_hits"] == 0


@pytest.mark.parametrize("target,field,value", [
    ("model", "canonical_slug", "example/alias"),
    ("catalog", "id", "example/other"),
    ("catalog", "endpoints", []),
    ("endpoint", "tag", "provider/new-tag"),
    ("endpoint", "supported_parameters", ["max_tokens", "temperature"]),
    ("endpoint", "context_length", None),
    ("endpoint", "max_completion_tokens", 99),
    ("pricing", "completion", None),
    ("pricing", "prompt", 0),
    ("pricing", "prompt", "0.000000251"),
    ("pricing", "completion", "0.00000101"),
    ("pricing", "internal_reasoning", "0.000001"),
    ("pricing", "request", "0.003"),
    ("pricing", "other", {"tiers": []}),
    ("pricing", "input_cache_write", "0.00005"),
    ("pricing", "input_cache_read", "0.00004"),
])
def test_reject_unverified_price_or_identity_before_charge(tmp_path, fake, target, field, value):
    ledger = BudgetLedger(tmp_path/"b.db")
    obj = fake.endpoint["pricing"] if target == "pricing" else getattr(fake, target)
    obj[field] = value
    with pytest.raises(ProviderError):
        chat(gateway(ledger, fake))
    assert not fake.bodies and ledger.report()["attempts"] == 0


def test_base_tag_rejects_multiple_possible_endpoints(tmp_path, fake):
    ledger = BudgetLedger(tmp_path/"b.db")
    fake.catalog["endpoints"].append(dict(fake.endpoint, tag="provider"))
    with pytest.raises(ProviderError, match="unambiguous"):
        chat(gateway(ledger, fake, provider="provider"))
    assert ledger.report()["attempts"] == 0


def test_strong_tier_accepts_ceiling_and_rejects_higher_price(tmp_path, fake):
    ledger = BudgetLedger(tmp_path/"b.db")
    fake.endpoint["pricing"].update(prompt="0.000001", completion="0.000004")
    gate = gateway(ledger, fake, tier="strong", cache_mode="cold")
    chat(gate)
    fake.endpoint["pricing"]["completion"] = "0.00000400001"
    with pytest.raises(ProviderError):
        chat(gate)
    assert len(fake.bodies) == 1


def test_invalid_caps_and_persisted_lower_cap(tmp_path, fake):
    path = tmp_path/"b.db"
    for cap in ("7.000000001", -1, "NaN", True):
        with pytest.raises(ProviderError):
            BudgetLedger(path, cap)
    ledger = BudgetLedger(path, cap_usd="0.002100001")
    BudgetLedger(path, cap_usd="0.0020999999")
    assert BudgetLedger(path, cap_usd=7).report()["cap_usd"] == 0.002099999
    with pytest.raises(BudgetExceeded):
        chat(gateway(ledger, fake))
    assert not fake.bodies


def test_concurrent_workers_share_inflight_reservations(tmp_path, fake):
    path = tmp_path/"global.db"
    first, second = BudgetLedger(path, cap_usd="0.003"), BudgetLedger(path)
    started, release = threading.Event(), threading.Event()

    def hold():
        started.set()
        assert release.wait(5)

    fake.on_chat = hold
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(chat, gateway(first, fake))
        try:
            assert started.wait(5)
            for stage in ("extract", "induct"):
                with pytest.raises(BudgetExceeded):
                    chat(gateway(second, fake), stage)
            assert second.report()["inflight_calls"] == 1
            assert second.report()["billed_usd"] is None
            assert second.report()["unknown_reserved_usd"] == 0.0021
        finally:
            release.set()
        assert waiting.result() == {"ok": True}
    chat(gateway(second, fake), "induct")
    assert len(fake.bodies) == 2 and first.report()["committed_usd"] == 0.00005


@pytest.mark.parametrize("outcome", ["timeout", "missing_cost", "byok", "unknown_billing_mode", "missing_usage",
                                     "model", "provider", "reasoning", "completion", "overcharge", "unmatched_price",
                                     "unknown_finish"])
def test_unreconciled_or_overrun_stops_campaign_across_restarts(tmp_path, fake, outcome):
    path = tmp_path/"global.db"
    ledger = BudgetLedger(path)
    known_cost = True
    if outcome == "timeout":
        def timeout():
            raise TimeoutError("fixture-key")
        fake.on_chat = timeout
        known_cost = False
    elif outcome == "missing_cost":
        del fake.response["usage"]["cost"]
        known_cost = False
    elif outcome == "byok":
        fake.response["usage"]["is_byok"] = True
        known_cost = False
    elif outcome == "unknown_billing_mode":
        del fake.response["usage"]["is_byok"]
        known_cost = False
    elif outcome == "missing_usage":
        del fake.response["usage"]
        known_cost = False
    elif outcome in ("model", "provider"):
        fake.response[outcome] = "unexpected"
    elif outcome == "reasoning":
        fake.response["usage"]["completion_tokens_details"]["reasoning_tokens"] = 22
    elif outcome == "completion":
        fake.response["usage"]["completion_tokens"] = 101
    elif outcome == "unmatched_price":
        fake.response["usage"]["cost"] = 0.000026  # below reservation, above verified endpoint rates
    elif outcome == "unknown_finish":
        del fake.response["choices"][0]["finish_reason"]
    else:
        fake.response["usage"]["cost"] = 8.5
    with pytest.raises(BudgetExceeded) as error:
        chat(gateway(ledger, fake))
    assert "fixture-key" not in str(error.value)
    reopened = BudgetLedger(path)
    summary = reopened.report()
    assert summary["halted"] and summary["failed_calls"] == 1
    assert summary["unknown_reserved_usd"] == (0 if known_cost else 0.0021)
    assert (summary["billed_usd"] is not None) == known_cost
    if outcome == "overcharge":
        assert summary["billed_usd"] == 8.5 and summary["remaining_usd"] == 0
    with pytest.raises(BudgetExceeded):
        chat(gateway(reopened, fake), "other")
    assert len(fake.bodies) == 1


@pytest.mark.parametrize("invalid", [
    dict(finish_reason="length", message=dict(content="{}")),
    dict(finish_reason="stop", message=dict(refusal="declined", content="{}")),
    dict(finish_reason="stop", message=dict(tool_calls=[{}], content="{}")),
    dict(finish_reason="stop", message=dict(content="[]")),
    dict(finish_reason="stop", message=dict(content='{"a":1,"a":2}')),
])
def test_reconciled_invalid_result_not_cached_and_retry_has_own_hold(tmp_path, fake, invalid):
    ledger = BudgetLedger(tmp_path/"b.db", cap_usd=0.002125)
    gate = gateway(ledger, fake)
    original = deepcopy(fake.response["choices"])
    fake.response["choices"] = [invalid]
    with pytest.raises(ProviderError):
        chat(gate)
    fake.response["choices"] = original
    assert chat(gate) == {"ok": True}
    totals = ledger.report()
    assert totals["billed_usd"] == 0.00005 and totals["retries"] == 1
    assert totals["failed_calls"] == 1 and totals["cache_hits"] == 0
    first, retried = ledger.receipts()
    assert retried["retry_of"] == first["id"]


def test_no_key_and_preflight_never_send_authorization(tmp_path, fake, monkeypatch):
    ledger = BudgetLedger(tmp_path/"b.db")
    gate = gateway(ledger, fake)
    monkeypatch.delenv("OPENROUTER_API_KEY")
    gate.verify()
    with pytest.raises(ProviderError, match="OPENROUTER_API_KEY"):
        chat(gate)
    assert len(fake.network) == 2 and ledger.report()["attempts"] == 0


def test_cache_races_converge_before_spending_again(tmp_path, fake):
    ledger = BudgetLedger(tmp_path/"b.db")
    barrier = threading.Event()
    other_done = threading.Event()
    left = gateway(ledger, fake)
    verify = left.verify

    def delayed():
        data = verify()
        barrier.set()
        assert other_done.wait(5)
        return data

    left.verify = delayed
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiter = pool.submit(chat, left)
        try:
            assert barrier.wait(5)
            chat(gateway(ledger, fake))
        finally:
            other_done.set()
        assert waiter.result() == {"ok": True}
    assert ledger.report()["cache_hits"] == 1 and len(fake.bodies) == 1


def test_unsettled_hold_survives_worker_loss(tmp_path, fake):
    path = tmp_path/"global.db"
    worker = BudgetLedger(path, cap_usd="0.003")
    # Simulate the durable point immediately before a worker sends, where a
    # subsequent worker cannot know whether the network received its request.
    worker._reserve("abandoned", "extract", "cold", 2_100_000, {"tier": "cheap"})
    reopened = BudgetLedger(path, cap_usd=7)
    with pytest.raises(BudgetExceeded, match="remaining"):
        chat(gateway(reopened, fake), "other")
    assert not fake.bodies and reopened.report()["inflight_reserved_usd"] == 0.0021
