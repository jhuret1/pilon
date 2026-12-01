"""Receipt and idempotency checks using fake transport and invented messages only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
import json
import threading
from types import SimpleNamespace

import pytest

from experiments import resumable_pilot as api


MODEL, TAG = 'example/frozen', 'pinned/test'
SCHEMA = {'type': 'object', 'properties': {'v': {'type': 'string'}}, 'required': ['v'],
          'additionalProperties': False}
MSG = [dict(role='user', content='toy')]
STAGE = 'b1_single_pass'


class Wire:
    def __init__(self, finishes):
        self.finishes = iter(finishes)
        self.requests = []
        self.before_post = None

    def __call__(self, req, timeout):
        if req.get_method() == 'GET':
            payload = dict(id=MODEL, canonical_slug=MODEL, endpoints=[dict(tag=TAG, provider_name='Pinned',
                           context_length=32000, max_completion_tokens=16000, supported_parameters=[
                               'structured_outputs', 'max_tokens', 'temperature'],
                           pricing=dict(prompt='0.00000020', completion='0.000001'))])
            return 200, json.dumps(dict(data=payload)).encode()
        body = json.loads(req.data)
        cap = body['max_tokens']
        self.requests.append((cap, timeout))
        if self.before_post:
            self.before_post(cap)
        state = next(self.finishes)
        if state == 'unknown':
            return 503, b'{}'
        output = 7 if state == 'stop' else cap if state != 'short' else 17
        finish = 'length' if state in ('short', 'length') else state
        result = dict(model=MODEL, provider='Pinned', usage=dict(cost=str(Decimal(output)/1_000_000),
                      is_byok=False, prompt_tokens=21, completion_tokens=output),
                      choices=[dict(finish_reason=finish, message=dict(content='{"v":"ok"}'))])
        return 200, json.dumps(result).encode()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'toy-key')
    return api.GuardedRunLedger(tmp_path/'toy.sqlite', 7)


def settings(wire):
    return dict(model=MODEL, provider=TAG, tier='cheap', source_hash='a'*64, prompt_version='old',
                max_output_tokens=4096, cache_mode='warm', transport=wire)


def call(gate, msg=MSG, stage=STAGE, schema=SCHEMA):
    return gate.chat(stage, msg, schema)


def test_legacy_success_and_paid_capped_failure_reused_without_base_resubmission(setup):
    # Original unmodified ledger/gateway writes the historical records (no finish_reason).
    old = api.campaign.RunLedger(setup.path, 7)
    wire = Wire(['stop', 'length', 'stop'])
    legacy = api.OpenRouterGateway(old, **settings(wire))
    cached = [dict(role='user', content='already complete')]
    assert call(legacy, cached) == {'v': 'ok'}
    with pytest.raises(api.ProviderError):
        call(legacy)
    seen = []
    gate = api.AdaptiveGateway.make(setup, audit=seen.append, **settings(wire))
    assert call(gate, cached) == call(gate) == call(gate) == {'v': 'ok'}
    assert wire.requests == [(4096, 60), (4096, 60), (12288, 180)]
    assert [e['cache_hit'] for e in seen] == [True, False, True]
    assert seen[1]['prior_receipt_id'] == 2 and seen[1]['expanded_receipt_id'] == 3
    assert seen[1]['historical_billed_usd'] == '0.004096' and seen[1]['incremental_billed_usd'] == '0.000007'
    assert seen[2]['incremental_billed_usd'] == '0' and seen[2]['receipts'][0]['finish'] is None
    assert seen[0]['base_key'] == old.receipts()[0]['cache_key']
    assert seen[1]['base_key'] == old.receipts()[1]['cache_key']
    assert seen[1]['expanded_key'] == old.receipts()[2]['cache_key']


@pytest.mark.parametrize('bad', ['short', 'content_filter', 'unknown'])
def test_other_failures_never_automatically_retried_even_after_restart(setup, bad):
    wire = Wire([bad])
    for _ in range(2):
        gate = api.AdaptiveGateway.make(setup, audit=lambda e: None, **settings(wire))
        with pytest.raises(api.ProviderError):
            call(gate)
    assert wire.requests == [(4096, 60)]


def test_expanded_failure_consumes_only_one_attempt_including_warm_relaunch(setup):
    wire = Wire(['length', 'length'])
    seen = []
    for _ in range(2):
        gate = api.AdaptiveGateway.make(setup, audit=seen.append, **settings(wire))
        with pytest.raises(api.ProviderError):
            call(gate)
    assert wire.requests == [(4096, 60), (12288, 180)]
    assert seen[0]['receipts'][0]['finish'] == 'length'
    assert seen[1]['incremental_billed_usd'] == '0'
    assert seen[0]['expanded_receipt_id'] == seen[1]['expanded_receipt_id'] == 2


@pytest.mark.parametrize("stage", api.STAGES)
def test_study_replays_verified_exhaustion_and_advances(setup, stage):
    from experiments.full_study import OutputLimitExhausted, StudyTape
    wire = Wire(["length", "length", "stop"])
    next_msg = [dict(role="user", content="next case")]
    for _ in range(2):
        events = []
        gate = api.AdaptiveGateway.make(setup, audit=events.append, **settings(wire))
        tape = StudyTape(gateway=gate, events=events)
        with pytest.raises(OutputLimitExhausted):
            tape(stage, MSG, SCHEMA)
        assert tape(stage, next_msg, SCHEMA) == {"v": "ok"}
        tape.verify_complete()
        replay = StudyTape(entries=tape.entries, events=events)
        with pytest.raises(OutputLimitExhausted):
            replay(stage, MSG, SCHEMA)
        assert replay(stage, next_msg, SCHEMA) == {"v": "ok"}
        replay.verify_complete()
        events[0]["receipts"][1]["finish"] = "other"
        with pytest.raises(ValueError, match="matching truncation receipts"):
            StudyTape(entries=tape.entries, events=events)(stage, MSG, SCHEMA)
    assert wire.requests == [(4096, 60), (12288, 180), (4096, 60)]


def test_study_unknown_second_completion_latches_without_another_call(setup):
    from experiments.full_study import StudyTape
    wire = Wire(["length", "unknown"])
    events = []
    gate = api.AdaptiveGateway.make(setup, audit=events.append, **settings(wire))
    tape = StudyTape(gateway=gate, events=events)
    for msg in (MSG, [dict(role="user", content="next case")]):
        with pytest.raises(api.ProviderError):
            tape(STAGE, msg, SCHEMA)
    with pytest.raises(api.ProviderError):
        tape.verify_complete()
    assert not tape.entries and len(wire.requests) == 2


def test_racing_retry_and_inflight_do_not_double_reserve(setup):
    started, release = threading.Event(), threading.Event()
    wire = Wire(['length', 'stop'])
    def block(cap):
        if cap == 12288:
            started.set()
            assert release.wait(5)
    wire.before_post = block
    def go():
        return call(api.AdaptiveGateway.make(api.GuardedRunLedger(setup.path, 7), audit=lambda e: None,
                                             **settings(wire)))
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(go)
        assert started.wait(5)
        try:
            with pytest.raises(api.ProviderError):
                go()
        finally:
            release.set()
        assert first.result() == {'v': 'ok'}
    assert wire.requests == [(4096, 60), (12288, 180)]


def test_full_cap_reservation_and_semantically_typed_p0_schema(setup):
    wire = Wire(['length', 'stop'])
    seen = []
    gate = api.AdaptiveGateway.make(setup, audit=seen.append, **settings(wire))
    schema = deepcopy(SCHEMA)
    schema['properties']['v'] = {'enum': [None, 'oak']}
    call(gate, stage='p0_semantic_review', schema=schema)
    assert 'type' not in schema['properties']['v']
    assert api._typed_schema(schema)['properties']['v']['type'] == ['string', 'null']
    assert seen[0]['base_key'] == api._wire_key(gate.base, 'p0_semantic_review', MSG, api._typed_schema(schema))
    low, high = setup.receipts()
    assert high['reserve'] - low['reserve'] == 8192*1000
    assert {r['price']['max_output_tokens'] for r in (low, high)} == {4096, 12288}


def test_campaign_wrapper_preserves_replay_and_checks_sidecar_for_report(setup, tmp_path, monkeypatch):
    seen = []
    wire = Wire(['length', 'stop'])

    def toy_run(args):
        directory = api.campaign.fresh_directory(args.out, 'example')
        api.campaign.save(directory/'run.json', {'config': {'arm': args.arm}})
        gate = api.campaign.OpenRouterGateway(api.campaign.RunLedger(setup.path, 7), **settings(wire))
        live = api.campaign.ChatTape(gate)
        assert live(STAGE, MSG, SCHEMA) == {'v': 'ok'}
        replay = api.campaign.ChatTape(entries=live.entries)
        assert replay(STAGE, MSG, SCHEMA) == {'v': 'ok'}
        replay.verify_complete()
        seen.append(live.entries)
        api.campaign.save(directory/'report.json', {'caveats': []})
        (directory/'report.md').write_text('# Test', encoding='utf-8')
        (directory/'report.html').write_text('<main></main>', encoding='utf-8')
        return {'status': 'complete'}

    monkeypatch.setattr(api.campaign, 'run', toy_run)
    dest = tmp_path/'wrapper'
    assert api.run(SimpleNamespace(arm='B1', cache_mode='warm', max_output_tokens=4096, out=dest)) == {
        'status': 'complete'}
    assert len(seen[0]) == 1
    attestation = api.verify_sidecar(dest)
    assert attestation['implementation_sha256'] == api._source_digest()
    assert '12 288' in (dest/'report.html').read_text(encoding='utf-8')
    assert api.campaign.load(dest/'report.json')['adaptive_output_policy']['policy'] == api.POLICY
    data = api.campaign.load(dest/'adaptive-policy.json')
    assert data['events'][0]['prior_receipt_id'] == 1
    data['events'][0]['prior_receipt_id'] = 99999
    api.campaign.save(dest/'adaptive-policy.json', data)
    with pytest.raises(ValueError, match='changed'):
        api.verify_sidecar(dest)
