"""Toy-data contract tests for optional BERTopic and grounded Induct adapters."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from experiments import grouping as g


MODEL = dict(category='atelier', categories=['vases'], facets=[
    dict(key='finish', label='Coating', aliases=['Glaze'], values=['glossy'])])


def demand(rid, text):
    return dict(id=rid, text=text, family='vases', category='atelier', role='demand',
                source='message', query_class='vases')


def catalog(rid, sku, text):
    return dict(id=rid, product_id=sku, text=text, family='vases', category='atelier')


REQUESTS = [demand('a', 'satin please'), demand('b', 'satin if possible'),
            demand('c', 'a grooved rim'), demand('d', 'rounded for me')]
PRODUCTS = [catalog('rec1', 'A', 'Glaze: satin\nRim: grooved'),
            catalog('rec2', 'B', 'Glaze: glossy\nRim: rounded')]


class FixtureTopics:
    """Deliberate membership fixtures for tests of mapping logic, not BERTopic results."""
    def __init__(self, labels, words=None):
        self.labels, self.words = labels, words or {}

    def fit(self, documents):
        assert set(documents) == set(self.labels)
        return self.labels, self.words, dict(fitted=False, reason='test_fixture')


def test_b2_maps_topics_through_visible_fields_and_withholds_noise():
    topics = FixtureTopics(dict(a=0, b=0, c=0, d=-1))
    out = g._b2(MODEL, REQUESTS, PRODUCTS, topics)
    assert [(r['request_id'], r['kind']) for r in out['criteria']] == [
        ('a', 'missing_value'), ('b', 'missing_value'), ('c', 'unresolved'), ('d', 'unresolved')]
    assert out['opportunities'] == [dict(family='vases', key='finish', value='satin', kind='missing_value')]
    proof, = out['assignments']
    assert proof['product_id'] == 'A' and proof['quote'] == PRODUCTS[0]['text'][proof['start']:proof['end']]
    assert out['grouping']['topic_map'] == [dict(family='vases', topic=0, keys=['finish'])]
    # A c-TF-IDF word can independently map a singleton criterion in an otherwise mixed topic.
    topics.words = {0: ['grooved']}
    extra = g._b2(MODEL, REQUESTS, PRODUCTS, topics)
    assert {o['key'] for o in extra['opportunities']} == {'rim', 'finish'}


def test_b2_unavailable_is_reported_before_inference(monkeypatch):
    def missing(self):
        raise g.TopicUnavailable('missing clustering package')
    monkeypatch.setattr(g.LocalTopics, 'backend', property(missing))
    for arm in ('B2', 'P3'):
        out = g.run_variant(arm, model=MODEL, requests=REQUESTS, products=PRODUCTS,
                            chat=lambda *a: pytest.fail('must preflight before charged review'))
        assert len(out['errors']) == 4 and not out['criteria']
        assert all(e['stage'] == 'topic_preflight' and e['variant'] == arm for e in out['errors'])


def test_pinned_embeddings_cover_each_text_and_detect_changes(tmp_path):
    path = tmp_path / 'fixture.json'
    path.write_text(json.dumps({g.fingerprint('one'): [1, 0]}))
    digest = sha256(path.read_bytes()).hexdigest()
    topics = g.LocalTopics(g.TopicConfig(str(path), digest, precomputed=True))
    assert topics.vector_source(['one']) == [[1, 0]]
    with pytest.raises(KeyError):
        topics.vector_source(['changed'])
    path.write_text('{}')
    with pytest.raises(g.TopicUnavailable, match='digest'):
        g.LocalTopics(topics.config).vector_source(['one'])
    _, _, trace = topics.fit({'a': 'one'})
    assert not trace['fitted'] and trace['reason'] == 'insufficient_documents'


def _candidate(key, proposed, label, quote):
    return dict(key=key, proposed_key=proposed, label=label, assessment='attribute_gap',
                definition='requested detail', category_refs=['vases'], aliases=[],
                demand_records=[dict(record_id=key, count=1, quote=quote, start=0, end=len(quote))])


def test_p3_merges_only_anchored_equivalent_candidates_and_preserves_every_citation():
    candidates = [_candidate('m', 'lip_detail', 'Rim', 'raised lip'),
                  _candidate('n', 'rim', 'Rim', 'grooved rim'),
                  _candidate('o', 'neck', 'Neck', 'narrow opening'),
                  _candidate('p', 'other_rim_name', 'Rim', 'rounded lip')]
    original = deepcopy(candidates)
    merged, trace = g._consolidate('vases', candidates, MODEL, PRODUCTS,
                                   FixtureTopics(dict(m=0, n=0, o=0, p=-1)))
    assert [r['proposed_key'] for r in merged] == ['rim', 'neck', 'other_rim_name']
    assert [p['record_id'] for p in merged[0]['demand_records']] == ['m', 'n']
    assert trace['merges'] == [dict(target='rim', members=['m', 'n'])]
    assert candidates == original


def answer(stage, messages, schema):
    assert stage == 'p0_semantic_review'
    rid, = schema['properties']['record_id']['enum']
    row = next(r for r in REQUESTS if r['id'] == rid)
    rim = rid in ('c', 'd')
    return dict(record_id=rid, interpretation='A customer specification', criteria=[
        dict(assessment='attribute_gap' if rim else 'value_gap', label='Rim' if rim else 'Coating',
             proposed_key='rim' if rim else None, category_refs=['vases'], fact_key=None if rim else 'finish',
             value='grooved' if rim else 'satin', matched_value=None, quote=row['text'], start=0,
             end=len(row['text']), rationale='From the request')])


def _base():
    data = dict(model=MODEL, requests=REQUESTS, products=PRODUCTS)
    artifacts = []
    out = g.pipelines.run_variant('P0', **data, chat=answer, extraction_artifacts=artifacts)
    assert not out['errors'] and len(artifacts) == 2
    bundle = g.freeze_induct_inputs('P0', **data, output=out, extraction_artifacts=artifacts)
    return data, out, bundle


def test_p3_group_is_passed_to_extraction_before_projection(monkeypatch):
    from experiments import components

    data = dict(model=MODEL, requests=REQUESTS[2:], products=PRODUCTS)
    monkeypatch.setattr(components, 'dependency_state', lambda _: dict(state='available'))
    monkeypatch.setattr(g.LocalTopics, 'backend', None)
    monkeypatch.setattr(g.LocalTopics, 'vector_source', None)
    monkeypatch.setattr(g.LocalTopics, 'fit', lambda self, docs: (dict.fromkeys(docs, 0), {}, {}))
    extracted_keys = []
    def test_extract(candidate, records, model, **kwargs):
        extracted_keys.append(candidate['key'])
        return dict(g.pipelines.extract(candidate, records, model, exhaustive=True), component={'toy': True})
    monkeypatch.setattr(components, 'extract_component', test_extract)
    def aliases(stage, messages, schema):
        response = answer(stage, messages, schema)
        if response['record_id'] == 'd':
            response['criteria'][0]['proposed_key'] = 'lip_profile'
        return response
    artifacts = []
    result = g.run_variant('P3', **data, chat=aliases, extraction_artifacts=artifacts)
    assert not result['errors'] and extracted_keys == ['rim'] and len(artifacts) == 1
    assert {p['record_id'] for p in artifacts[0]['candidates'][0]['demand_records']} == {'c', 'd'}
    assert len(result['assignments']) == 2 and result['grouping'][0]['merges']


def test_p4_reuses_actual_preprojection_artifacts_selects_a_subset_and_binds_context():
    data, base, bundle = _base()
    original = deepcopy(bundle)
    def keep_one(stage, messages, schema):
        assert stage == 'p4_induct'
        cards = json.loads(messages[-1]['content'])['candidates']
        i, = [c['id'] for c in cards if c['key'] == 'rim']
        assert all(c['product_facts'] for c in cards)
        return dict(groups=[dict(target=i, members=[i])], abstain=[1-i])
    out = g.run_variant('P4', **data, chat=keep_one, base_artifacts=bundle)
    assert not out['errors'] and out['criteria'] == base['criteria']
    assert out['assignments'] == [a for a in base['assignments'] if a['key'] == 'rim']
    assert len(out['assignments']) == 2 and bundle == original
    with pytest.raises(ValueError, match='mismatch'):
        g.run_variant('P4', **dict(data, products=PRODUCTS[:1]), chat=keep_one, base_artifacts=bundle)
    bundle['body']['criteria'].clear()
    with pytest.raises(ValueError, match='mismatch'):
        g.run_variant('P4', **data, chat=keep_one, base_artifacts=bundle)


def test_p4_rejects_cross_field_merges_and_fabricated_rows():
    data, _, bundle = _base()
    out = g.run_variant('P4', **data, chat=lambda *a: dict(groups=[dict(target=0, members=[0, 1])],
                                                         abstain=[]), base_artifacts=bundle)
    assert not out['opportunities'] and not out['assignments']
    assert out['grouping']['decisions'][0]['rejected']
    for bad in [dict(groups=[dict(target=0, members=[0, 0])], abstain=[1]),
                dict(groups=[], abstain=[0, 1], assignments=[{'invented': 'SKU'}])]:
        invalid = g.run_variant('P4', **data, chat=lambda *a: bad, base_artifacts=bundle)
        assert invalid['errors'] and not invalid['assignments']


def test_p4_can_merge_duplicate_proposals_with_one_explicit_product_field():
    rows = [demand('c', 'a grooved rim'), demand('d', 'rounded for me')]
    data = dict(model=MODEL, requests=rows, products=PRODUCTS)
    def synonyms(stage, messages, schema):
        response = answer(stage, messages, schema)
        if response['record_id'] == 'd':
            response['criteria'][0]['proposed_key'] = 'lip_profile'
        return response
    artifacts = []
    out = g.pipelines.run_variant('P0', **data, chat=synonyms, extraction_artifacts=artifacts)
    assert {a['key'] for a in out['assignments']} == {'rim', 'lip_profile'}
    bundle = g.freeze_induct_inputs('P0', **data, output=out, extraction_artifacts=artifacts)
    def merge(stage, messages, schema):
        cards = json.loads(messages[-1]['content'])['candidates']
        i, = [c['id'] for c in cards if c['key'] == 'rim']
        return dict(groups=[dict(target=i, members=[0, 1])], abstain=[])
    assisted = g.run_variant('P4', **data, chat=merge, base_artifacts=bundle)
    decisions, = assisted['grouping']['decisions']
    assert decisions['accepted'] and not decisions['rejected']
    assert assisted['opportunities'] == [dict(family='vases', key='rim', kind='missing_attribute', value='')]
    assert {(a['product_id'], a['value']) for a in assisted['assignments']} == {('A', 'grooved'), ('B', 'rounded')}


def test_p5_reexecutes_both_endpoints_on_identical_inputs_and_blocks_shared_reviews():
    calls = {}
    def endpoint(name):
        calls[name] = []
        def capture(stage, messages, schema):
            calls[name].append((stage, deepcopy(messages), deepcopy(schema)))
            return answer(stage, messages, schema)
        return capture
    endpoints = {n: endpoint(n) for n in ('endpoint_a', 'endpoint_b')}
    args = dict(model=MODEL, requests=REQUESTS, products=PRODUCTS, endpoints=endpoints)
    paired = g.run_pair('P0', **args)
    assert paired['request_ids'] == [r['id'] for r in REQUESTS]
    assert calls['endpoint_a'] == calls['endpoint_b'] and len(calls['endpoint_b']) == len(REQUESTS)
    assert paired['outputs']['endpoint_a'] == paired['outputs']['endpoint_b']
    with pytest.raises(ValueError, match='independently'):
        g.run_pair('P0', **args, review_cache={})


def test_real_bertopic_on_precomputed_toy_vectors_when_installed(tmp_path):
    pytest.importorskip('bertopic')
    pytest.importorskip('hdbscan')
    pytest.importorskip('umap')
    docs, vectors = {}, {}
    for group, word in enumerate(('glazed', 'woven')):
        for i in range(12):
            text = f'{word} material sample {i}'
            docs[f'{group}-{i}'] = text
            vectors[g.fingerprint(text)] = [1-group, group, (i+1)/100, ((i+1)%3)/100]
    path = tmp_path / 'vectors.json'
    path.write_text(json.dumps(vectors))
    engine = g.LocalTopics(g.TopicConfig(str(path), sha256(path.read_bytes()).hexdigest(), True))
    labels, words, trace = engine.fit(docs)
    assert set(labels) == set(docs) and trace['fitted']
    assert trace['outliers'] + sum(trace['topics'].values()) == len(docs)
    assert set(words) == set(trace['topics']) and trace['versions']['bertopic']
