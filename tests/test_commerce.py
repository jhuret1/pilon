"""Source/import boundaries, conversation evidence and the offline vertical slice."""
from copy import deepcopy
import io
import json
import socket
from urllib.error import HTTPError

import pytest

from pilon.cli import main
from pilon.commerce.config import validate_config
from pilon.commerce.demo import source_fixtures, supplied_reviews, run_demo
from pilon.commerce.http import ConnectorError, _NoRedirect, request_json
from pilon.commerce.snapshot import prepare, save_snapshot, fetch_and_save
from pilon.loop.app import create_app
from pilon.loop.semantic import annotate_records, reviewed_benchmark
from pilon.loop.store import Queue
from pilon.model_review import validate_response, review_model_context


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError('Tests must not contact live source accounts or models')
    monkeypatch.setattr(socket, 'create_connection', blocked)
    monkeypatch.setattr(socket, 'getaddrinfo', blocked)


def inputs():
    config, shop, chat = source_fixtures()
    return prepare(config, shop, chat)


def test_connector_config_dry_run_is_no_write_no_credentials(tmp_path, monkeypatch, capsys):
    config, _, _ = source_fixtures()
    file = tmp_path / 'config.json'
    file.write_text(json.dumps(config), encoding='utf-8')
    for name in ('SHOPIFY_ACCESS_TOKEN', 'GORGIAS_EMAIL', 'GORGIAS_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    assert main(['connect', 'shopify-gorgias', '--config', str(file), '--output-dir', str(tmp_path/'out')]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['dry_run'] and report['source_api_calls'] == 0
    assert not (tmp_path/'out').exists()


@pytest.mark.parametrize('change', [
    lambda c: c['shopify'].update(shop='https://shop.myshopify.com'),
    lambda c: c['shopify'].update(shop='shop.myshopify.com.evil.example'),
    lambda c: c['gorgias'].update(domain='user:password@shop.gorgias.com'),
    lambda c: c['gorgias'].update(api_key='secret-value'),
    lambda c: c['shopify'].update(query=''),
    lambda c: c['gorgias'].update(view_id=True),
    lambda c: c.update(window_end='2026-02-31'),
    lambda c: c.update(window_start='2026-12-01'),
])
def test_bad_configuration_rejected_without_connecting(change):
    config, _, _ = source_fixtures()
    change(config)
    with pytest.raises(ValueError):
        validate_config(config)


def test_snapshot_reuses_inputs_and_rejects_corruption(tmp_path):
    model, demands, assets, manifest = inputs()
    one = save_snapshot(tmp_path, model, demands, assets, manifest)
    two = save_snapshot(tmp_path, model, demands, assets, manifest)
    assert one['snapshot_id'] == two['snapshot_id']
    assert len(list((tmp_path/'snapshots').iterdir())) == 1
    old_pointer = (tmp_path/'latest.json').read_bytes()
    path = tmp_path/'snapshots'/one['snapshot_id']/'catalog.jsonl'
    path.write_bytes(b'broken')
    with pytest.raises(ValueError, match='corrupt'):
        save_snapshot(tmp_path, model, demands, assets, manifest)
    assert (tmp_path/'latest.json').read_bytes() == old_pointer


def test_failed_fetch_keeps_last_snapshot_and_never_loads_a_model(tmp_path, monkeypatch):
    config, shop, chat = source_fixtures()
    old = save_snapshot(tmp_path, *prepare(config, shop, chat))
    from pilon.commerce import shopify, gorgias
    monkeypatch.setattr(shopify, 'fetch_shopify', lambda **_: shop)
    def failed(**_):
        raise ValueError('Source unavailable')
    monkeypatch.setattr(gorgias, 'fetch_gorgias', failed)
    with pytest.raises(ValueError, match='Source unavailable'):
        fetch_and_save(config, tmp_path, environ=dict(SHOPIFY_ACCESS_TOKEN='not-real', GORGIAS_EMAIL='test@example.invalid', GORGIAS_API_KEY='not-real'))
    assert json.loads((tmp_path/'latest.json').read_text())['snapshot_id'] == old['snapshot_id']


def test_normalized_completeness_not_just_top_level_fetch_flag():
    config, shop, chat = source_fixtures()
    shop['definitions_complete'] = False
    model, _, _, manifest = prepare(config, shop, chat)
    assert not model['source_connector']['complete']
    assert not manifest['source']['catalog_complete']


def test_fetch_time_does_not_change_content_identity():
    config, shop, chat = source_fixtures()
    one = prepare(config, shop, chat)
    shop['fetched_at'] = '2030-01-01T00:00:00Z'
    shop['request_count'] = 999
    chat.update(ticket_pages=30, message_pages=800, duplicate_messages=14)
    assert prepare(config, shop, chat) == one


@pytest.mark.parametrize('target,field,value', [
    ('shop', 'shop', 'other.myshopify.com'), ('shop', 'query', 'product_type:Shoes'),
    ('shop', 'api_version', '2025-10'), ('chat', 'tenant', 'other.gorgias.com'),
    ('chat', 'view_id', 456), ('chat', 'view_id', None),
])
def test_snapshot_scope_must_match_config(target, field, value):
    config, shop, chat = source_fixtures()
    (shop if target == 'shop' else chat)[field] = value
    with pytest.raises(ValueError, match='provenance'):
        prepare(config, shop, chat)


def test_commerce_review_keeps_complete_schema_without_product_payload():
    model, _, _, _ = inputs()
    model['variants'] = [{'description':'DO NOT SEND PRODUCT INSTANCE ' * 10000}]
    context = review_model_context(model)
    assert context['facets'] == model['facets']
    assert context['metafield_definitions'] == model['metafield_definitions']
    assert context['categories'] == model['categories']
    assert 'DO NOT SEND PRODUCT INSTANCE' not in json.dumps(context)
    assert len(json.dumps(context)) < 60000
    assert 'variants' in model  # original full model is still available to Extract


def test_conversation_repeat_counts_once_and_never_creates_agent_demand():
    model, demands, _, _ = inputs()
    annotated = annotate_records(model, demands, supplied_reviews(model, demands))
    bp = reviewed_benchmark(model, annotated)
    laptop = next(c for c in bp['candidates'] if c.get('requested_value') == '16-inch')
    assert laptop['demand_events'] == 2
    assert len(laptop['demand_records']) == 2
    assert len(demands) == 8
    assert not any('free-shipping' in row['text'] for row in demands)


def test_conversation_context_change_invalidates_review():
    model, demands, _, _ = inputs()
    annotated = annotate_records(model, demands, supplied_reviews(model, demands))
    annotated[0]['conversation_context'][0]['text'] = 'A different reference product.'
    with pytest.raises(ValueError, match='source context'):
        reviewed_benchmark(model, annotated)


def test_quote_cannot_span_two_messages_or_come_from_agent():
    model, demands, _, _ = inputs()
    row = demands[0]
    review = supplied_reviews(model, demands)[0]
    review['criteria'] = [dict(review['criteria'][0], start=0, end=len(row['text']), quote=row['text'])]
    safe, invalid = validate_response(model, row, review)
    assert invalid == 1 and safe['criteria'][0]['assessment'] == 'unresolved'
    assert safe['criteria'][0]['quote'] == row['customer_spans'][0]['quote']
    review['criteria'][0].update(start=0, end=10, quote=row['conversation_context'][0]['text'])
    assert validate_response(model, row, review)[1] == 1


class Opener:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []
    def open(self, request, timeout):
        self.calls.append(request)
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return io.BytesIO(value)


def test_http_retries_transient_without_echoing_error_body():
    error = HTTPError('https://test.gorgias.com/api/tickets', 429, 'SECRET', {'Retry-After':'0'}, io.BytesIO(b'SECRET'))
    opener = Opener([error, b'{"data":[]}'])
    pauses = []
    assert request_json('GET', 'https://test.gorgias.com/api/tickets', opener=opener, sleep=pauses.append) == {'data':[]}
    assert len(opener.calls) == 2 and pauses == [0]
    opener = Opener([HTTPError('unused', 401, 'SECRET', {}, io.BytesIO(b'SECRET'))])
    with pytest.raises(ConnectorError) as exc:
        request_json('GET', 'https://test.gorgias.com/api/tickets', opener=opener)
    assert 'SECRET' not in str(exc.value)


def test_transport_blocks_redirect_and_unbounded_response():
    with pytest.raises(ConnectorError):
        _NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.example')
    with pytest.raises(ConnectorError, match='size limit'):
        request_json('GET', 'https://test.gorgias.com/api/tickets', max_bytes=4, opener=Opener([b'{"too":"large"}']))
    with pytest.raises(ConnectorError):
        request_json('GET', 'https://test.gorgias.com.evil.example/api')


def test_demo_completes_with_grounded_projection_and_unknowns(tmp_path):
    result = run_demo(tmp_path/'demo', tmp_path/'jobs.sqlite')
    queue = Queue(tmp_path/'jobs.sqlite')
    assert result['conversations'] == 8 and result['inference_calls'] == 0
    benchmark = queue.get(result['benchmark_job'])
    enrichment = queue.get(result['enrichment_job'])
    assert benchmark['status'] == enrichment['status'] == 'completed'
    assert len(benchmark['result']['benchmark']['candidates']) == 5  # four proposals + one unresolved
    assert enrichment['result']['projection'] is not None
    projection = enrichment['result']['projection']
    changes = projection['assignment_changes']
    assert len(changes) == 2
    assert all(c['product_id'].endswith('/Product/3') for c in changes)
    laptop = next(f for f in projection['projected_model']['facets'] if f.get('metafield_key') == 'laptop_size')
    assert laptop['value_scopes']['16-inch'] == ['Bags']
    weather = next(f for f in projection['projected_model']['facets'] if f.get('metafield_key') == 'weather_resistance')
    assert not weather['values']
    assert enrichment['payload']['synthetic']
    again = run_demo(tmp_path/'demo', tmp_path/'jobs.sqlite')
    assert again == result
    assert len(queue.jobs()) == 2


def test_commerce_ui_is_read_only_and_links_to_actual_benchmark(tmp_path):
    result = run_demo(tmp_path/'demo', tmp_path/'jobs.sqlite')
    queue = Queue(tmp_path/'jobs.sqlite')
    app = create_app(queue)
    statuses = []
    def request(method):
        return b''.join(app(dict(PATH_INFO='/commerce', HTTP_HOST='127.0.0.1:8473', REQUEST_METHOD=method), lambda status, headers: statuses.append(status)))
    body = request('GET').decode()
    assert 'Supplied' in body or 'supplied decisions' in body
    assert result['benchmark_job'] in body
    assert 'Already covered' in body and 'account not connected' in body
    assert request('HEAD') == b''
    request('POST')
    assert statuses == ['200 OK', '200 OK', '405 Method Not Allowed']
    assert len(queue.jobs()) == 2
