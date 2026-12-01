"""Adapters on invented records and injected completions. No provider is configured."""
from copy import deepcopy
import json
import sys
from types import SimpleNamespace

import pytest

from experiments import pipelines


MODEL = dict(category='atelier', categories=['vases', 'rugs'], facets=[
    dict(key='finish', label='Surface finish', values=['glossy'], aliases=['Coating'], scopes=['vases']),
    dict(key='pile', label='Pile', values=['felt'], aliases=[], scopes=['rugs']),
])


def request(text, rid='ask', family='vases'):
    return dict(id=rid, role='demand', text=text, category='atelier', family=family,
                query_class=family, source='message')


def product(rid, sku, text, family='vases'):
    return dict(id=rid, product_id=sku, family=family, category='atelier', text=text)


PRODUCTS = [product('page1', 'A', 'Coating: satin\nRim: grooved'),
            product('page2', 'B', 'Coating: glossy\nRim: rounded'),
            product('r1', 'R', 'Rim: serrated', family='rugs')]


def run(variant, demands, products=PRODUCTS, chat=None):
    return pipelines.run_variant(variant, model=MODEL, requests=demands, products=products, chat=chat)


def semantic_answer(row, state, *, key=None, matched=None, proposed=None, value=None, label=None, quote=None):
    quote = quote or row['text']
    start = row['text'].index(quote)
    return dict(record_id=row['id'], interpretation='An atelier specification', criteria=[
        dict(assessment=state, label=label or key or 'Unknown', value=value, fact_key=key,
             matched_value=matched, proposed_key=proposed, category_refs=[row['family']],
             quote=quote, start=start, end=start+len(quote), rationale='Requirement from customer')])


def test_b0_full_path_literal_alias_conflict_and_no_evidence():
    demands = [request('satin and grooved please'),
               request('Coating: glossy', 'known'), request('Coating: chalky', 'absent'),
               request('something sculptural', 'ambiguous')]
    rows = PRODUCTS + [product('other_page', 'B', 'Rim: pointed')]
    out = run('B0', demands, rows, chat=lambda *args: pytest.fail('B0 attempted inference'))
    assert not out['errors']
    assert {(c['request_id'], c['key'], c['kind'], c['value']) for c in out['criteria']} == {
        ('ask', 'finish', 'missing_value', 'satin'), ('ask', 'rim', 'missing_attribute', 'grooved'),
        ('known', 'finish', 'covered', 'glossy'), ('absent', 'finish', 'missing_value', 'chalky'),
        ('ambiguous', '', 'unresolved', '')}
    assert {(o['key'], o['value']) for o in out['opportunities']} == {('finish', 'satin'), ('rim', '')}
    assert {(a['product_id'], a['key'], a['value']) for a in out['assignments']} == {
        ('A', 'finish', 'satin'), ('A', 'rim', 'grooved')}
    for row in out['criteria']:
        text = next(d['text'] for d in demands if d['id'] == row['request_id'])
        assert text[row['start']:row['end']] == row['quote']


def test_b1_one_pass_full_universe_and_schema_without_semantic_postprocessing():
    original = deepcopy((PRODUCTS, MODEL))
    r = request('satin')
    proof = dict(key='finish', value='satin', product_id='A', record_id='page1',
                 quote='Coating: satin', start=0, end=13)
    # This quote has a wrong endpoint. Preserve it for independent evidence scoring.
    calls = []

    def fake(stage, messages, schema):
        context = json.loads(messages[-1]['content'])
        calls.append(context['request']['id'])
        assert stage == 'b1_single_pass' and set(schema['required']) == set(pipelines.FIELD_NAMES)
        assert context['model'] == MODEL
        assert context['products'] == PRODUCTS[:2]
        assert context['request'] == r
        return dict(criteria=[dict(key='finish', value='satin', kind='missing_value',
                                   quote='satin', start=0, end=5)],
                    opportunities=[dict(key='finish', value='satin', kind='missing_value')],
                    assignments=[proof])

    out = run('B1', [r], chat=fake)
    assert calls == ['ask'] and not out['errors']
    assert out['criteria'][0]['request_id'] == 'ask'
    assert out['assignments'] == [dict(proof, family='vases')]
    assert (PRODUCTS, MODEL) == original


def test_p0_native_semantics_lexical_extraction_and_pure_projection(monkeypatch):
    demands = [request('Give me a soft sheen', 'one'), request('a fluted lip', 'two'),
               request('finish in chalky white', 'three'), request('anything else', 'four')]
    answers = [semantic_answer(demands[0], 'value_gap', key='finish', value='satin', label='Coating'),
               semantic_answer(demands[1], 'attribute_gap', proposed='rim', value='grooved', label='Rim'),
               semantic_answer(demands[2], 'value_gap', key='finish', value='chalky', label='Coating'),
               semantic_answer(demands[3], 'unresolved', value='ambiguous', label='Unknown')]
    stage_calls, projections = [], []
    native_projection = pipelines.build_projection

    def record_projection(model, candidates, extractions):
        projections.append(candidates[0]['key'])
        return native_projection(model, candidates, extractions)

    monkeypatch.setattr(pipelines, 'build_projection', record_projection)

    def fake(stage, messages, schema):
        assert messages[0]['content'] == pipelines.model_review.SYSTEM_PROMPT
        assert 'Pile' in messages[1]['content'] and 'page1' not in messages[1]['content']
        rid, = schema['properties']['record_id']['enum']
        stage_calls.append((stage, rid))
        return next(answer for answer in answers if answer['record_id'] == rid)

    out = run('P0', demands, chat=fake)
    assert not out['errors']
    assert stage_calls == [('p0_semantic_review', r['id']) for r in demands]
    assert sorted(projections) == ['finish', 'rim']
    assert [(c['kind'], c['key'], c['value']) for c in out['criteria']] == [
        ('missing_value', 'finish', 'satin'), ('missing_attribute', 'rim', 'grooved'),
        ('missing_value', 'finish', 'chalky'), ('unresolved', '', '')]
    assert {(o['key'], o['value']) for o in out['opportunities']} == {('finish', 'satin'), ('rim', '')}
    assert {(a['product_id'], a['key'], a['value']) for a in out['assignments']} == {
        ('A', 'finish', 'satin'), ('A', 'rim', 'grooved'), ('B', 'rim', 'rounded')}
    for a in out['assignments']:
        text = next(p['text'] for p in PRODUCTS if p['id'] == a['record_id'])
        assert text[a['start']:a['end']] == a['quote']


def test_p0_native_validator_and_abstention_on_conflicting_or_unlabeled_evidence():
    demand = request('a fluted rim')
    answer = semantic_answer(demand, 'attribute_gap', proposed='rim', value='fluted', label='Rim')
    rows = [product('a', 'A', 'Rim: fluted'), product('b', 'A', 'Rim: rounded'),
            product('c', 'B', 'The lip seems fluted.')]
    result = run('P0', [demand], rows, lambda *args: answer)
    assert result['criteria'][0]['kind'] == 'missing_attribute'
    assert not result['opportunities'] and not result['assignments'] and not result['errors']
    answer['criteria'][0]['quote'] = 'fabricated quote'
    invalid = run('P0', [demand], rows, lambda *args: answer)
    assert invalid['criteria'][0]['kind'] == 'unresolved'
    assert invalid['errors'][0]['request_id'] == demand['id']


@pytest.mark.parametrize('variant', ['B1', 'P0'])
def test_missing_provider_failed_and_over_limit_requests_are_explicit(variant):
    demands = [request('glossy')]
    missing = run(variant, demands)
    assert missing['errors'][0]['variant'] == variant
    assert not missing['criteria']

    def fails(*args):
        raise RuntimeError('private provider details')

    failure = run(variant, demands, chat=fails)
    assert failure['errors'][0]['reason'] == 'RuntimeError'
    assert 'private' not in str(failure)
    oversized = run(variant, [request('x' * pipelines.MAX_INPUT_CHARS)],
                    chat=lambda *args: pytest.fail('Oversized payload reached the caller'))
    assert 'TooLarge' in oversized['errors'][0]['reason']
    assert not oversized['criteria']


def test_oversized_family_products_rejected_whole_by_b1():
    rows = PRODUCTS + [product('last', 'last', 'z' * pipelines.MAX_INPUT_CHARS)]
    out = run('B1', [request('satin')], rows, chat=lambda *args: pytest.fail('No trimming allowed'))
    assert out['errors'] and not out['criteria']


def test_b1_explicit_abstention_and_bad_response_do_not_merge():
    answers = iter([dict(criteria=[], opportunities=[], assignments=[]),
                    dict(criteria=[dict(key='', kind='unresolved', value='', quote='hmm', start=0, end=3)],
                         opportunities=[], assignments=[])])
    out = run('B1', [request('query', 'a'), request('hmm', 'b')], chat=lambda *args: next(answers))
    assert [row['request_id'] for row in out['errors']] == ['a']
    assert [row['request_id'] for row in out['criteria']] == ['b']
    assert not out['opportunities'] and not out['assignments']


def test_shared_native_review_and_preprojection_inputs_for_component_arms(monkeypatch):
    observed = []
    encoder = lambda text: [1.0]
    demand = request('a fluted rim')
    answer = semantic_answer(demand, 'attribute_gap', proposed='rim', value='grooved', label='Rim')
    reviews = {}
    stages = []

    def fake_chat(stage, messages, schema):
        stages.append(stage)
        return answer

    def fake_component(candidate, records, model, *, method, retrieval, top_k, chat, encoder):
        observed.append((method, retrieval, top_k, encoder, len(records)))
        result = pipelines.extract(candidate, records, model, exhaustive=True)
        result['component'] = dict(method=method, retrieval=retrieval, state='measured', rejected=[])
        return result

    module = SimpleNamespace(extract_component=fake_component,
                             dependency_state=lambda name: dict(state='available', reason='installed'))
    monkeypatch.setitem(sys.modules, 'experiments.components', module)
    kwargs = dict(model=MODEL, requests=[demand], products=PRODUCTS, chat=fake_chat, review_cache=reviews)
    native = pipelines.run_variant('P0', **kwargs)
    for arm, retrieval, vector in [('P1', 'exhaustive', None), ('P1', 'lexical', None),
                                   ('P2', 'hybrid', encoder)]:
        traces = []
        seen_candidates = []

        def grouping(family, candidates):
            seen_candidates.append((family, candidates[0]['proposed_key']))
            return candidates

        out = pipelines.run_variant(arm, **kwargs, encoder=vector, top_k=1,
                                    regime='common' if retrieval == 'exhaustive' else 'free',
                                    candidate_transform=grouping, extraction_artifacts=traces)
        assert not out['errors']
        assert out['criteria'] == native['criteria'] and out['assignments'] == native['assignments']
        assert out['components'][0]['retrieval'] == retrieval
        assert seen_candidates == [('vases', 'rim')]
        assert traces[0]['opportunities'] == {'rim': [['missing_attribute', '']]}
        assert len(traces[0]['extractions'][0]['assignments']) == 2
        traces[0]['model']['category'] = 'detached'
        assert MODEL['category'] == 'atelier'
        assert observed[-1] == ('langextract', retrieval, 1, vector, 2)
    assert stages == ['p0_semantic_review']
    changed = dict(demand, text='a different request')
    pipelines.run_variant('P0', **dict(kwargs, requests=[changed]))
    assert stages == ['p0_semantic_review'] * 2


def test_optional_components_preflight_without_inference(monkeypatch):
    missing = SimpleNamespace(dependency_state=lambda name: dict(state='blocked', reason='package missing'))
    monkeypatch.setitem(sys.modules, 'experiments.components', missing)
    chat = lambda *args: pytest.fail('A blocked arm must not call inference')
    for arm in ('P1', 'P2'):
        out = run(arm, [request('grooved')], chat=chat)
        assert out['errors'][0]['variant'] == arm and out['errors'][0]['reason'] == 'package missing'
    missing.dependency_state = lambda name: dict(state='available')
    assert run('P2', [request('grooved')], chat=chat)['errors'][0]['reason'] == 'missing pinned embedding encoder'


def test_native_common_examines_the_entire_family_and_free_caps_lexical_retrieval():
    demand = request('a fluted rim')
    answer = semantic_answer(demand, 'attribute_gap', proposed='rim', value='grooved', label='Rim')
    kwargs = dict(model=MODEL, requests=[demand], products=PRODUCTS, chat=lambda *args: answer, top_k=1)
    common = pipelines.run_variant('P0', **kwargs, regime='common')
    free = pipelines.run_variant('P0', **kwargs, regime='free')
    assert len(common['assignments']) == 2 and len(free['assignments']) == 1
