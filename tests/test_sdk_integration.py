import pytest
from pilon.sdk import Evidence, ExtractionResult, FactContract, LegacyExtractorAdapter, signal_from_record
from pilon.loop.extraction import extract
from pilon.loop.projection import build_projection


class SizeExtractor:
    def extract(self, signal, fact):
        if '16-inch' not in signal.text:
            return ExtractionResult(fact_key=fact.key)
        start = signal.text.index('16-inch')
        return ExtractionResult(fact_key=fact.key, decision='present', value='16-inch',
                                evidence=(Evidence.from_span(signal, start, start + 7),))


def fixtures():
    fact = FactContract(key='laptop.size', definition='Supported laptop diagonal size', category='bags')
    candidate = dict(key=fact.key, fact_key=fact.key, label='Laptop size',
                     definition=fact.definition, gap_type='value_gap', aliases=[])
    records = [dict(id='p1-text', role='catalog', source='fixture', category='bags',
                    product_id='p1', text='🧳 Fits a 16-inch laptop.'),
               dict(id='p2-text', role='catalog', source='fixture', category='bags',
                    product_id='p2', text='Bag dimensions only; no compatibility statement.')]
    model = dict(category='bags', facets=[dict(key=fact.key, label='Laptop size', values=['13-inch'])],
                 existing_facets=[fact.key])
    return fact, candidate, records, model


def test_sdk_extension_reaches_existing_projection_with_exact_proof():
    fact, candidate, records, model = fixtures()
    result = extract(candidate, records, model, exhaustive=True,
                     extractor=LegacyExtractorAdapter(SizeExtractor(), fact))
    projection = build_projection(model, [candidate], [result])
    assert len(projection['assignment_changes']) == 1
    assignment = projection['assignment_changes'][0]
    assert '16-inch' in str(assignment)
    assert 'p1' in str(assignment)
    assert result['unknown_products'] == ['p2']
    assert model['facets'][0]['values'] == ['13-inch']


def test_context_changes_and_variant_guard():
    fact, candidate, records, _ = fixtures()
    row = records[0]
    assert signal_from_record(row).context_hash != signal_from_record({**row, 'product_type': 'Backpacks'}).context_hash
    with pytest.raises(ValueError, match='variant'):
        LegacyExtractorAdapter(SizeExtractor(), fact)(candidate, {**row, 'variant_id': 'v1'})


def test_bad_proof_cannot_enter_legacy_projection():
    fact, candidate, records, model = fixtures()
    class BadExtractor(SizeExtractor):
        def extract(self, signal, fact):
            result = super().extract(signal, fact)
            return result.model_copy(update={'evidence': [result.evidence[0].model_copy(update={'product_id': 'wrong'}).model_dump()]})
    with pytest.raises(ValueError, match='ownership'):
        extract(candidate, records[:1], model, exhaustive=True,
                extractor=LegacyExtractorAdapter(BadExtractor(), fact))


def test_absent_value_cannot_silently_become_positive_legacy_assignment():
    fact, candidate, records, model = fixtures()
    class AbsentExtractor(SizeExtractor):
        def extract(self, signal, fact):
            return super().extract(signal, fact).model_copy(update={'decision': 'absent'})
    with pytest.raises(ValueError, match='negative-value mapping'):
        extract(candidate, records[:1], model, exhaustive=True,
                extractor=LegacyExtractorAdapter(AbsentExtractor(), fact))


def test_durable_sdk_bridge_reuses_records_without_recalling_extractor(tmp_path):
    from pilon.runtime import LocalRuntime
    from pilon.sdk import ExtractorSpec
    fact, candidate, records, model = fixtures()
    class Counted(SizeExtractor):
        calls = 0
        def extract(self, signal, fact):
            self.calls += 1
            return super().extract(signal, fact)
    counted = Counted()
    adapter = LegacyExtractorAdapter(counted, fact, runtime=LocalRuntime(tmp_path / 'bridge.sqlite'),
                                     spec=ExtractorSpec(name='fixture-size', version='1'))
    first = extract(candidate, records, model, exhaustive=True, extractor=adapter)
    again = extract(candidate, records, model, exhaustive=True, extractor=adapter)
    assert counted.calls == 2
    assert first['assignments'] == again['assignments']
    assert first['unknown_products'] == again['unknown_products']


def test_sdk_bridge_keeps_cross_source_conflicts_blocked():
    fact, candidate, records, model = fixtures()
    class Sizes:
        def extract(self, signal, fact):
            value = '13-inch' if '13-inch' in signal.text else '16-inch'
            start = signal.text.index(value)
            return ExtractionResult(fact_key=fact.key, decision='present', value=value,
                                    evidence=(Evidence.from_span(signal, start, start + len(value)),))
    contradictory = [records[0], {**records[0], 'id': 'p1-other', 'text': 'Fits only a 13-inch laptop.'}]
    result = extract(candidate, contradictory, model, exhaustive=True,
                     extractor=LegacyExtractorAdapter(Sizes(), fact))
    assert result['assignments'] == []
    assert len(result['conflicts']) == 1
    assert set(result['conflicts'][0]['competing_values']) == {'13-inch', '16-inch'}
    projection = build_projection(model, [candidate], [result])
    assert projection['assignment_changes'] == []
