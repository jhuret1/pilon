"""Commerce ownership must survive the handoff and independent projection checks."""
from copy import deepcopy
import socket

import pytest

from pilon.loop.enrichment import prepare_enrichment
from pilon.loop.extraction import extract
from pilon.loop.projection import build_projection


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Variant guard tests must not contact source accounts or models')
    monkeypatch.setattr(socket, 'create_connection', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)


@pytest.fixture
def model():
    return dict(category='Commerce', source_system='shopify', categories=['Bags', 'Shoes'],
                facets=[
                    dict(key='product_color', label='Color', owner_type='PRODUCT', values=['Black'],
                         value_scopes={'Black': ['Bags']}),
                    dict(key='variant_color', label='Color', owner_type='PRODUCTVARIANT', values=['Black'],
                         value_scopes={'Black': ['Bags']}),
                ], assignments=[],
                variant_assignments=[dict(fact_key='variant_color', product_id='P1',
                                          variant_id='V1', value='Black')],
                variants=[dict(product_id='P1', variant_id='V1')])


def source(product_id='P2', product_type='Shoes'):
    return dict(id=product_id + '/description', product_id=product_id, role='catalog',
                source='shopify', category='Commerce', owner_type='PRODUCT',
                product_type=product_type, text='Color: Green')


def proposal(target, **changes):
    return dict(dict(key='review_' + (target or 'new_field'), fact_key=target, label='Color',
                     gap_type='value_gap', detection='agent_semantic_review',
                     requested_value='Green', demand_records=[]), **changes)


class ParentQueue:
    """Capture job creation; validation must finish before enqueue is called."""
    def __init__(self, model, candidates):
        self.parent = dict(status='completed', payload=dict(model=model, records=[], synthetic=True),
                           result=dict(benchmark=dict(candidates=candidates)))
        self.enqueued = []

    def get(self, _):
        return deepcopy(self.parent)

    def enqueue(self, model, records, **kwargs):
        self.enqueued.append(deepcopy(dict(model=model, records=records, **kwargs)))
        return 'child'


def extract_for(model, key, rows, **changes):
    candidate = dict(key=key, label='Color', gap_type='value_gap', **changes)
    extraction = extract(candidate, rows, model=model, exhaustive=True)
    return candidate, extraction


@pytest.mark.parametrize('candidate_owner', [None, 'PRODUCT', 'PRODUCTVARIANT'])
def test_enrichment_rejects_existing_variant_field_before_job_creation(model, candidate_owner):
    candidate = proposal('variant_color')
    if candidate_owner is not None:
        candidate['owner_type'] = candidate_owner
    queue = ParentQueue(model, [candidate])
    before = deepcopy(queue.parent)
    with pytest.raises(ValueError, match='PRODUCTVARIANT'):
        prepare_enrichment(queue, 'parent', [candidate['key']], [source()])
    assert queue.enqueued == []
    assert queue.parent == before


def test_enrichment_rejects_new_variant_field_before_job_creation(model):
    candidate = proposal(None, key='review_variant_finish', proposed_key='variant_finish',
                         gap_type='schema_gap', owner_type='PRODUCTVARIANT')
    queue = ParentQueue(model, [candidate])
    with pytest.raises(ValueError, match='PRODUCTVARIANT'):
        prepare_enrichment(queue, 'parent', [candidate['key']], [source()])
    assert queue.enqueued == []


def test_enrichment_rejects_legacy_variant_target_resolution(model):
    candidate = dict(key='variant_color', label='Color', gap_type='coverage_gap')
    queue = ParentQueue(model, [candidate])
    with pytest.raises(ValueError, match='PRODUCTVARIANT'):
        prepare_enrichment(queue, 'parent', ['variant_color'], [source()])
    assert queue.enqueued == []


def test_mixed_selection_does_not_create_a_partial_job(model):
    candidates = [proposal('product_color'), proposal('variant_color')]
    queue = ParentQueue(model, candidates)
    with pytest.raises(ValueError, match='PRODUCTVARIANT'):
        prepare_enrichment(queue, 'parent', [c['key'] for c in candidates], [source()])
    assert queue.enqueued == []


@pytest.mark.parametrize('ownership_source', ['model', 'candidate', 'new_field'])
def test_grouped_product_targets_retain_declared_ownership(model, ownership_source):
    candidate = proposal('product_color')
    if ownership_source == 'candidate':
        model['facets'][0].pop('owner_type')
        candidate['owner_type'] = 'PRODUCT'
    elif ownership_source == 'new_field':
        candidate.update(fact_key=None, proposed_key='product_finish', gap_type='schema_gap', owner_type='PRODUCT')
    queue = ParentQueue(model, [candidate])
    assert prepare_enrichment(queue, 'parent', [candidate['key']], [source()]) == 'child'
    assert len(queue.enqueued) == 1
    grouped, = queue.enqueued[0]['options']['prepared_benchmark']['candidates']
    assert grouped['owner_type'] == 'PRODUCT'
    assert grouped['key'] == ('product_finish' if ownership_source == 'new_field' else 'product_color')


@pytest.mark.parametrize('candidate_owner', [None, 'PRODUCT'])
@pytest.mark.parametrize('source_owner', [None, 'PRODUCT'])
def test_projection_blocks_original_variant_to_parent_reproduction(model, candidate_owner, source_owner):
    row = source()
    if source_owner is None:
        row.pop('owner_type')
    changes = {} if candidate_owner is None else dict(owner_type=candidate_owner)
    candidate, extraction = extract_for(model, 'variant_color', [row], **changes)
    # Text extraction can still yield a parent claim; projection must not trust it.
    assert extraction['assignments'][0]['product_id'] == 'P2'
    assert extraction['assignments'][0]['value'] == 'Green'
    before = deepcopy((model, candidate, extraction))
    projection = build_projection(model, [candidate], [extraction])
    assert projection['projected_model'] == model
    assert not projection['assignment_changes'] and not projection['schema_changes']
    assert projection['summary']['accepted_assignments'] == 0
    assert projection['blocked'][0]['reason'] == 'unsupported_variant_target'
    assert (model, candidate, extraction) == before
    # Publication uses this same independent rebuild from embedded inputs.
    inputs = projection['validation_inputs']
    assert build_projection(model, inputs['candidates'], inputs['extractions']) == projection


def test_projection_recognizes_variant_fact_reference_even_with_a_review_key(model):
    candidate, extraction = extract_for(model, 'review_variant', [source()], fact_key='variant_color')
    projection = build_projection(model, [candidate], [extraction])
    assert projection['projected_model'] == model
    assert projection['blocked'][0]['reason'] == 'unsupported_variant_target'


def test_projection_blocks_new_explicit_variant_target(model):
    candidate, extraction = extract_for(model, 'new_variant_color', [source()], owner_type='PRODUCTVARIANT')
    candidate['gap_type'] = 'schema_gap'
    projection = build_projection(model, [candidate], [extraction])
    assert projection['projected_model'] == model
    assert projection['blocked'][0]['reason'] == 'unsupported_variant_target'


@pytest.mark.parametrize('marker', [dict(owner_type='PRODUCTVARIANT'), dict(variant_id='V1')])
def test_projection_blocks_variant_assignments_even_for_product_target(model, marker):
    candidate, extraction = extract_for(model, 'product_color', [source()], owner_type='PRODUCT')
    extraction['assignments'][0].update(marker)
    projection = build_projection(model, [candidate], [extraction])
    assert projection['projected_model'] == model
    assert projection['blocked'][0]['reason'] == 'unsupported_variant_assignment'


@pytest.mark.parametrize('location', ['source', 'proof'])
@pytest.mark.parametrize('marker', [dict(owner_type='PRODUCTVARIANT'), dict(variant_id='V1')])
def test_variant_evidence_cannot_be_relabelled_as_product_catalog(model, location, marker):
    candidate, extraction = extract_for(model, 'product_color', [source()], owner_type='PRODUCT')
    target = (extraction['source_records'][0] if location == 'source'
              else extraction['assignments'][0]['evidence'][0])
    target.update(marker)
    projection = build_projection(model, [candidate], [extraction])
    assert projection['projected_model'] == model
    assert projection['blocked'][0]['reason'] == 'invalid_evidence'
    assert 'variant_evidence_in_product_projection' in projection['blocked'][0]['details']['errors']


@pytest.mark.parametrize('new_field', [False, True])
def test_parent_fields_still_enrich_and_keep_accepted_product_type_scopes(model, new_field):
    candidate = (proposal(None, key='review_finish', proposed_key='finish', gap_type='schema_gap', owner_type='PRODUCT')
                 if new_field else proposal('product_color'))
    queue = ParentQueue(model, [candidate])
    prepare_enrichment(queue, 'parent', [candidate['key']], [source()])
    grouped, = queue.enqueued[0]['options']['prepared_benchmark']['candidates']
    extraction = extract(grouped, queue.enqueued[0]['records'], model=model, exhaustive=True)
    before = deepcopy(model)
    projection = build_projection(model, [grouped], [extraction])
    assert projection['summary']['accepted_assignments'] == 1
    assignment, = projection['assignment_changes']
    assert assignment['product_id'] == 'P2'
    assert assignment['after']['value'] == 'Green'
    changed = next(f for f in projection['projected_model']['facets'] if f['key'] == grouped['key'])
    assert changed['owner_type'] == 'PRODUCT'
    assert changed['value_scopes']['Green'] == ['Shoes']
    if new_field:
        assert changed['scopes'] == ['Shoes']
    else:
        assert changed['value_scopes']['Black'] == ['Bags']
    assert projection['projected_model']['variant_assignments'] == model['variant_assignments']
    assert projection['projected_model']['variants'] == model['variants']
    assert model == before


def test_mixed_projection_accepts_parent_only_and_excludes_variant_scope_evidence(model):
    parent, parent_extraction = extract_for(model, 'product_color', [source('P2', 'Shoes')], owner_type='PRODUCT')
    variant, variant_extraction = extract_for(model, 'variant_color', [source('P1', 'Bags')])
    projection = build_projection(model, [parent, variant], [parent_extraction, variant_extraction])
    assert projection['summary']['accepted_assignments'] == 1
    assert [change['fact_key'] for change in projection['assignment_changes']] == ['product_color']
    facets = {f['key']: f for f in projection['projected_model']['facets']}
    assert facets['product_color']['value_scopes'] == {'Black': ['Bags'], 'Green': ['Shoes']}
    assert facets['variant_color'] == model['facets'][1]
    assert projection['projected_model']['variant_assignments'] == model['variant_assignments']
    assert any(b['reason'] == 'unsupported_variant_target' for b in projection['blocked'])


def test_legacy_unowned_parent_fields_remain_supported(model):
    model.pop('source_system')
    model['facets'][0].pop('owner_type')
    row = source()
    row.pop('owner_type')
    candidate, extraction = extract_for(model, 'product_color', [row])
    projection = build_projection(model, [candidate], [extraction])
    assert projection['summary']['accepted_assignments'] == 1
    assert projection['assignment_changes'][0]['after']['value'] == 'Green'
