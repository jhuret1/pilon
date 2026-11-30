import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from pilon.sdk import (CandidateFacet, Evidence, ExecutionFingerprint, ExtractionResult,
                       ExtractorSpec, FactContract, Signal, canonical_json, content_hash)


def source(**updates):
    return Signal(id='product-text', source='fixture', category='bags', role='catalog',
                  text='🧳 e\u0301: Fits a 16-inch laptop.', product_id='p1', **updates)


def fact(**updates):
    return FactContract(key='laptop.size', definition='Supported laptop diagonal size',
                        category='bags', **updates)


def proof(s=None):
    s = s or source()
    start = s.text.index('16-inch')
    return Evidence.from_span(s, start, start + 7)


def test_json_round_trip_and_deep_immutability():
    s = source()
    p = proof(s)
    r = ExtractionResult(fact_key='laptop.size', value='16-inch', decision='present', evidence=(p,))
    assert ExtractionResult.from_json(r.model_dump_json()) == r
    assert r.verify(s, fact()).evidence[0].quote == '16-inch'
    with pytest.raises(ValidationError):
        r.evidence[0].quote = '17-inch'
    with pytest.raises(TypeError):
        r.evidence[0] = p
    with pytest.raises(ValidationError):
        r.model_copy(update={'value': ''})


@pytest.mark.parametrize('bad', [True, 1.0, '1', -1])
def test_offset_types(bad):
    with pytest.raises(ValueError):
        Evidence.from_span(source(), bad, 20)


@pytest.mark.parametrize('updates', [
    {'start': 0, 'end': 7}, {'document_hash': '0' * 64}, {'product_id': 'p2'},
    {'variant_id': 'v2'}, {'namespace': 'other-store'}, {'source': 'other'},
    {'record_id': 'other'}, {'quote': '17-inch'},
])
def test_grounding_rejects_wrong_unicode_identity_or_owner(updates):
    p = proof().model_copy(update=updates)
    with pytest.raises(ValueError):
        p.verify(source())


def test_unicode_is_not_normalized_and_uses_code_points():
    s = source()
    p = Evidence.from_span(s, 2, 4)
    assert p.quote == 'e\u0301'
    changed = s.model_copy(update={'text': s.text.replace('e\u0301', 'é')})
    with pytest.raises(ValueError):
        p.verify(changed)
    assert Evidence.from_span(s, 0, 1).quote == '🧳'
    with pytest.raises(ValueError):
        Signal(id='x', source='f', category='b', role='demand', text='\ud800')


def test_unknown_fields_versions_and_json_duplicate_keys_rejected():
    raw = source().model_dump(mode='json')
    for update in ({'contract_version': '2.0'}, {'unexpected': 'x'}, {'id': 42}, {'id': ' '}):
        with pytest.raises(ValueError):
            Signal.from_dict({**raw, **update})
    with pytest.raises(ValueError):
        Signal.from_json('{"id":"a","id":"b"}')


def test_model_construct_does_not_bypass_grounding_or_claim_boundary():
    p = Evidence.model_construct(**{**proof().model_dump(), 'start': True})
    with pytest.raises(ValueError):
        p.verify(source())
    r = ExtractionResult.model_construct(fact_key='laptop.size', decision='present',
                                         value='16-inch', evidence=())
    with pytest.raises(ValueError):
        r.verify(source(), fact())


def test_claim_domain_and_source_role():
    s = source()
    r = ExtractionResult(fact_key='laptop.size', value='16-inch', decision='present', evidence=(proof(s),))
    with pytest.raises(ValueError):
        r.verify(s, fact(values=('13-inch',)))
    demand = s.model_copy(update={'role': 'demand'})
    with pytest.raises(ValueError):
        r.verify(demand, fact())
    assert ExtractionResult(fact_key='laptop.size').verify(s, fact()).value is None
    for data in ({'decision': 'present'}, {'decision': 'unknown', 'value': '16-inch'},
                 {'decision': 'conflict'}, {'value': float('nan')}):
        with pytest.raises(ValueError):
            ExtractionResult(fact_key='laptop.size', **data)


def test_bool_is_not_numeric_domain_value():
    f = fact(values=(True, 1, '1'))
    assert f.values == (True, 1, '1')
    assert content_hash(True) != content_hash(1)
    with pytest.raises(ValueError):
        fact(values=('16', '16'))


def test_candidate_existing_gap_needs_target():
    with pytest.raises(ValueError):
        CandidateFacet(key='size-gap', category='bags', definition='Add size', gap_type='value_gap')


def test_fingerprint_canonical_config_and_selective_dependencies():
    s, f = source(), fact()
    a = ExtractorSpec(name='extractor', version='1', parameters_json='{"a":1,"b":2}')
    b = a.model_copy(update={'parameters_json': '{ "b": 2, "a": 1 }'})
    key = ExecutionFingerprint.build(s, f, a)
    assert key == ExecutionFingerprint.build(s, f, b)
    assert key.digest != ExecutionFingerprint.build(s, f.model_copy(update={'definition': 'New meaning'}), a).digest
    assert key.digest != ExecutionFingerprint.build(s.model_copy(update={'context': 'Changed context'}), f, a).digest
    assert key.digest != ExecutionFingerprint.build(s.model_copy(update={'namespace': 'other'}), f, a).digest
    assert key.digest != ExecutionFingerprint.build(s, f, a.model_copy(update={'prompt': 'v2'})).digest
    assert key.digest != ExecutionFingerprint.build(s, f, a, {'large': 'wide'}).digest
    with pytest.raises(ValueError):
        ExecutionFingerprint.build(s, f, a, [])
    with pytest.raises(ValueError):
        ExtractorSpec(name='x', version='1', parameters_json='{"a":1,"a":2}')


@pytest.mark.parametrize('value', [float('nan'), float('inf'), {1: 'bad'}, {'x': object()}, {1, 2}])
def test_noncanonical_values_rejected(value):
    with pytest.raises(ValueError):
        canonical_json(value)


def test_schema_is_exportable_and_describes_version_and_offsets():
    schema = Evidence.model_json_schema()
    assert schema['additionalProperties'] is False
    assert schema['properties']['contract_version']['const'] == '1.0'
    json.dumps(schema)


def test_named_plugin_discovery_is_lazy_and_duplicates_fail(monkeypatch):
    import pilon.plugins as plugins
    seen = []
    ep = SimpleNamespace(name='demo', value='demo:factory', dist=None, load=lambda: seen.append('load') or object)
    monkeypatch.setattr(plugins, 'entry_points', lambda **kw: [ep])
    assert plugins.list_plugins()[0].name == 'demo'
    assert seen == []
    assert plugins.load_plugin('demo') is object
    with pytest.raises(ValueError):
        plugins.load_plugin('missing')
    monkeypatch.setattr(plugins, 'entry_points', lambda **kw: [ep, ep])
    with pytest.raises(ValueError):
        plugins.load_plugin('demo')
