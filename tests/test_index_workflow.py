"""Integration boundaries: immutable source -> validated review -> useful report."""
import json

import pytest

from pilon.benchmarking.commands import load_config, read_demands, run_index
from pilon.loop.store import fingerprint
from pilon.model_review import run_benchmark
from pilon.providers import Client


def setup(tmp_path):
    provider = dict(version=1, provider=dict(kind='ollama', base_url='http://127.0.0.1:11434/v1', model='fixture', max_output_tokens=300),
                    limits=dict(max_requests=10, max_input_chars=120000, max_estimated_cost_usd=10, input_price_per_million=1, output_price_per_million=1),
                    benchmark=dict(max_records=20, max_model_chars=60000))
    (tmp_path/'inference.json').write_text(json.dumps(provider))
    (tmp_path/'queries.csv').write_text('id,query\nq1,cordless drill\n', encoding='utf-8')
    config = dict(version=1, source=dict(kind='meilisearch', url='http://127.0.0.1:7700', index='products', category='Tools'),
                  demands=dict(path='queries.csv', id_column='id', text_column='query'), inference_config='inference.json', output_dir='out')
    (tmp_path/'config.json').write_text(json.dumps(config))
    return load_config(tmp_path/'config.json'), provider


def snapshot():
    return dict(schema_version=1, model=dict(category='Tools', synthetic=True, facets=[dict(key='power', label='Power', values=['corded', 'cordless'])]),
                records=[], manifest=dict(sampled=True, documents_read=2, schema_completeness='unknown'))


def response(request, timeout):
    answer = dict(record_id='q1', interpretation='A drill without a cable', criteria=[dict(
        label='Power', value='cordless', assessment='represented', fact_key='power', matched_value='cordless', proposed_key=None,
        category_refs=[], quote='cordless', start=0, end=8, rationale='An existing value.')])
    return 200, json.dumps(dict(choices=[dict(finish_reason='stop', message=dict(content=json.dumps(answer)))])).encode()


def test_offline_preview_requires_no_fetch_and_no_credentials(tmp_path, monkeypatch):
    config, _ = setup(tmp_path)
    monkeypatch.setattr('pilon.adapters.meilisearch.read_meilisearch', lambda *a, **k: pytest.fail('network'))
    summary = run_index(config)
    assert summary['status'] == 'configured' and not (tmp_path/'out').exists()
    with pytest.raises(ValueError, match='--fetch'):
        run_index(config, execute=True)


def test_source_fetch_resume_outputs_and_content_integrity(tmp_path, monkeypatch):
    config, _ = setup(tmp_path)
    calls = []
    def fetch(*args, **kwargs):
        calls.append(1)
        return snapshot()
    monkeypatch.setattr('pilon.adapters.meilisearch.read_meilisearch', fetch)
    preview = run_index(config, fetch=True)
    assert preview['dry_run'] and len(calls) == 1
    result = run_index(config, execute=True, transport=response)
    assert result['status'] == 'completed' and len(calls) == 1
    report = json.loads((tmp_path/'out/benchmark/report.json').read_text())
    assert report['counts'] == {'represented': 1}
    assert report['rows'][0]['quote'] == 'cordless'
    assert report['source_manifest']['sampled'] is True
    assert 'Covered' in (tmp_path/'out/benchmark/report.html').read_text()
    repeated = run_index(config, fetch=True, execute=True, transport=lambda *a: pytest.fail('inference replay'))
    assert repeated['cached_reviews'] == 1 and len(calls) == 1
    file = tmp_path/'out/source-snapshot.json'
    damaged = json.loads(file.read_text())
    damaged['snapshot']['model']['category'] = 'Changed'
    file.write_text(json.dumps(damaged))
    with pytest.raises(ValueError, match='Snapshot changed'):
        run_index(config, execute=True)


def test_source_lock_is_not_removed_by_another_fetcher(tmp_path, monkeypatch):
    config, _ = setup(tmp_path)
    monkeypatch.setattr('pilon.adapters.meilisearch.read_meilisearch', lambda *a, **k: snapshot())
    (tmp_path/'out').mkdir()
    (tmp_path/'out/source.lock').write_text('owner')
    with pytest.raises(ValueError, match='Another source fetch'):
        run_index(config, fetch=True)
    assert (tmp_path/'out/source.lock').read_text() == 'owner'


def test_changed_adapter_identity_cannot_reuse_reviews(tmp_path):
    config, provider = setup(tmp_path)
    def factory(config, transport=None):
        return Client(config, transport=transport)
    factory.identity = dict(adapter='fixture', revision='one')
    kwargs = dict(output_dir=tmp_path/'run', db=tmp_path/'jobs.sqlite', client_factory=factory, transport=response)
    run_benchmark(snapshot()['model'], read_demands(config), provider, execute=True, **kwargs)
    state = json.loads((tmp_path/'run/checkpoint.json').read_text())
    assert state['identity']['adapter_hash'] == fingerprint(factory.identity)
    factory.identity['revision'] = 'two'
    with pytest.raises(ValueError):
        run_benchmark(snapshot()['model'], read_demands(config), provider, execute=True, **kwargs)


@pytest.mark.parametrize('bad', ['id,query\nq1,yes\nq1,no\n', 'id,query\n,missing\n', 'id,query\nq1,\n'])
def test_bad_requests_rejected_before_fetch(tmp_path, bad):
    config, _ = setup(tmp_path)
    (tmp_path/'queries.csv').write_text(bad)
    with pytest.raises(ValueError):
        run_index(config)


def test_report_escapes_user_markup_and_spreadsheet_formula(tmp_path, monkeypatch):
    config, _ = setup(tmp_path)
    monkeypatch.setattr('pilon.adapters.meilisearch.read_meilisearch', lambda *a, **k: snapshot())
    def malicious_text(request, timeout):
        status, body = response(request, timeout)
        content = json.loads(body)
        answer = json.loads(content['choices'][0]['message']['content'])
        answer['criteria'][0].update(rationale='<script>bad()</script>', value='=WEBSERVICE("https://example.invalid")')
        content['choices'][0]['message']['content'] = json.dumps(answer)
        return status, json.dumps(content).encode()
    run_index(config, fetch=True, execute=True, transport=malicious_text)
    file = tmp_path/'out/benchmark/reviews.json'
    from pilon.benchmarking.report import export_review_report
    export_review_report(file.parent)
    assert '<script>bad()' not in (file.parent/'report.html').read_text()
    assert "'=WEBSERVICE" in (file.parent/'report.csv').read_text()
    document = json.loads(file.read_text())
    document['reviews'][0]['interpretation'] = 'tampered'
    file.write_text(json.dumps(document))
    with pytest.raises(ValueError, match='checkpoint'):
        export_review_report(file.parent)


def test_input_output_collision_rejected(tmp_path):
    setup(tmp_path)
    file = tmp_path/'config.json'
    content = json.loads(file.read_text())
    content['output_dir'] = '.'
    file.write_text(json.dumps(content))
    with pytest.raises(ValueError, match='outside the output'):
        load_config(file)


@pytest.mark.parametrize('name', ['report.json', 'report.csv', 'report.html'])
def test_report_cannot_overwrite_runtime_database(tmp_path, name):
    config, provider = setup(tmp_path)
    with pytest.raises(ValueError, match='distinct'):
        run_benchmark(snapshot()['model'], read_demands(config), provider,
                      output_dir=tmp_path/'run', db=tmp_path/'run'/name, execute=True,
                      transport=lambda *a: pytest.fail('must fail before inference'))


def test_changed_snapshot_with_same_model_cannot_relabel_cached_reviews(tmp_path, monkeypatch):
    config, _ = setup(tmp_path)
    monkeypatch.setattr('pilon.adapters.meilisearch.read_meilisearch', lambda *a, **k: snapshot())
    run_index(config, fetch=True, execute=True, transport=response)
    file = tmp_path/'out/source-snapshot.json'
    envelope = json.loads(file.read_text())
    envelope['snapshot']['manifest']['documents_read'] = 999
    envelope['content_hash'] = fingerprint(envelope['snapshot'])
    file.write_text(json.dumps(envelope))
    with pytest.raises(ValueError, match='changed'):
        run_index(config, execute=True, transport=lambda *a: pytest.fail('must not call model'))


@pytest.mark.parametrize('changed', ['identity', 'usage'])
def test_report_rejects_relabelled_identity_or_accounting(tmp_path, monkeypatch, changed):
    from pilon.benchmarking.report import export_review_report
    config, _ = setup(tmp_path)
    monkeypatch.setattr('pilon.adapters.meilisearch.read_meilisearch', lambda *a, **k: snapshot())
    run_index(config, fetch=True, execute=True, transport=response)
    file = tmp_path/'out/benchmark/reviews.json'
    content = json.loads(file.read_text())
    if changed == 'identity':
        content['model_hash'] = 'another-model'
    else:
        content['inference']['calls'] = 0
    file.write_text(json.dumps(content))
    with pytest.raises(ValueError, match='checkpoint'):
        export_review_report(file.parent)


def test_csv_newlines_and_unicode_quotes_are_preserved(tmp_path, monkeypatch):
    import csv
    config, _ = setup(tmp_path)
    monkeypatch.setattr('pilon.adapters.meilisearch.read_meilisearch', lambda *a, **k: snapshot())
    run_index(config, fetch=True, execute=True, transport=response)
    path = tmp_path/'out/benchmark/report.csv'
    assert b'\r\r\n' not in path.read_bytes()
    with path.open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1 and rows[0]['quote'] == 'cordless'
