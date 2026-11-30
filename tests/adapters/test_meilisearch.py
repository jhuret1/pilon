"""Read-only protocol, provenance, and safety acceptance tests."""
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import traceback
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from pilon.adapters import meilisearch as adapter
from pilon.contracts import Evidence, Signal
from pilon.loop.benchmark import benchmark
from pilon.model_review import _validate, review_model_context


def config(**updates):
    return dict(kind='meilisearch', url='http://127.0.0.1:7700', index='products',
                category='Catalog', **updates)


class Source:
    def __init__(self, documents=(), *, settings=None, primary_key='id'):
        self.documents = deepcopy(list(documents))
        self.metadata = dict(uid='products', primaryKey=primary_key,
                             createdAt='2026-01-01T00:00:00Z', updatedAt='2026-01-01T00:00:00Z')
        self.settings = settings if settings is not None else dict(filterableAttributes=['color'],
                                                                   displayedAttributes=['*'])
        self.requests = []

    def response(self, request):
        parts = urlsplit(request.full_url)
        if parts.path.endswith('/settings'):
            return self.settings
        if parts.path.endswith('/documents'):
            query = parse_qs(parts.query)
            offset, limit = int(query['offset'][0]), int(query['limit'][0])
            return dict(results=self.documents[offset:offset + limit], offset=offset, limit=limit,
                        total=len(self.documents))
        assert parts.path == '/indexes/products'
        return self.metadata

    def __call__(self, request, timeout):
        self.requests.append((request, timeout))
        assert request.get_method() == 'GET' and request.data is None
        return 200, json.dumps(self.response(request), ensure_ascii=False).encode('utf-8')


def snapshot(documents=(), **options):
    return adapter.read_meilisearch(config(**options), transport=Source(documents))


def field(result, pointer):
    return result['manifest']['coverage']['field_statistics'][pointer]


def test_offline_validation_normalizes_without_accessing_environment_or_mutating(monkeypatch):
    original = config(fields=['color'], text_fields=['description'], api_key_env='MISSING_MEILI_KEY')
    original['url'] += '/'
    before = deepcopy(original)
    monkeypatch.setattr(adapter, 'os', SimpleNamespace(environ=None))
    monkeypatch.setattr(adapter, '_transport', lambda *args: pytest.fail('network during validation'))
    result = adapter.validate_config(original)
    assert result['url'] == 'http://127.0.0.1:7700'
    assert result['max_documents'] == 1000 and result['timeout_seconds'] == 10
    result['fields'].append('other')
    assert original == before
    assert adapter.validate_config(config())['text_fields'] == ['description']


@pytest.mark.parametrize('updates', [
    {'kind': 'other'}, {'url': 'http://example.org'}, {'url': 'https://u:SECRET@example.org'},
    {'url': 'https://example.org?token=SECRET'}, {'url': 'https://example.org#SECRET'},
    {'url': 'https://example.org/private/SECRET'}, {'url': 'https://example.org:' + '9' * 8},
    {'url': 'https://example.org\n'}, {'url': 'file:///tmp/SECRET'},
    {'url': 'http://127.0.0.1.evil.example'}, {'url': 'http://127.1'},
    {'url': 'http://2130706433'}, {'url': 'http://[::1%25lo]'},
    {'url': 'https://example.org\\@evil.example'}, {'url': 'https://example.org?'},
    {'url': 'https://example.org#'}, {'index': '../SECRET'}, {'index': ''},
    {'category': ''}, {'category': []}, {'max_documents': True}, {'max_documents': 0},
    {'max_documents': 10001}, {'page_size': 1001}, {'page_size': 0}, {'page_size': 1.5},
    {'max_documents': 10000, 'page_size': 1}, {'timeout_seconds': False},
    {'timeout_seconds': float('nan')}, {'timeout_seconds': float('inf')}, {'timeout_seconds': 61},
    {'api_key_env': 'SECRET-key'}, {'api_key': 'SECRET'}, {'fields': ['x', 'x']},
    {'fields': ['a,,b']}, {'fields': ['a..b']}, {'fields': ['*']}, {'fields': ['a. b']},
    {'fields': 'color'}, {'fields': [2]}, {'text_fields': None}, {'category_field': []},
])
def test_rejects_bad_config_with_safe_error(updates):
    value = config()
    value.update(updates)
    with pytest.raises(adapter.MeilisearchError) as error:
        adapter.validate_config(value)
    assert 'SECRET' not in str(error.value)


@pytest.mark.parametrize('url', ['https://search.example.org', 'https://search.example.org:7700/',
                                  'http://localhost:7700', 'http://127.0.0.2', 'http://[::1]:7700'])
def test_allows_https_and_loopback_origins(url):
    value = config()
    value['url'] = url
    assert adapter.validate_config(value)['url'] == url.rstrip('/')


def test_pagination_checks_boundaries_and_returns_frozen_shape():
    source = Source([dict(id=i, color='Red', description=f'  Original {i}\r\n') for i in range(5)])
    result = adapter.read_meilisearch(config(page_size=2), transport=source)
    assert set(result) == {'schema_version', 'model', 'records', 'manifest'}
    assert result['schema_version'] == 1
    assert len(result['records']) == 5
    requests = [parse_qs(urlsplit(req.full_url).query) for req, _ in source.requests
                if '/documents?' in req.full_url]
    assert [(q['offset'], q['limit']) for q in requests] == [(['0'], ['2']), (['2'], ['2']),
                                                           (['4'], ['2']), (['0'], ['0'])]
    manifest = result['manifest']
    assert manifest['request_count'] == 8
    assert manifest['coverage']['documents_complete'] is True
    assert manifest['coverage']['schema_complete'] is False
    assert manifest['consistency']['atomic_snapshot'] is False
    assert manifest['consistency']['status'] == 'no_change_detected'
    assert {timeout for _, timeout in source.requests} == {10}


def test_sampling_is_visible_and_limit_is_never_exceeded():
    source = Source([dict(id=i, description='raw', color=str(i)) for i in range(9)])
    result = adapter.read_meilisearch(config(max_documents=3, page_size=2), transport=source)
    coverage = result['manifest']['coverage']
    assert coverage['sampled'] is True and coverage['documents_complete'] is False
    assert coverage['scanned_documents'] == 3 and coverage['total_documents'] == 9
    assert coverage['selection'] == 'bounded_offset_prefix_not_random'
    assert len(result['records']) == 3
    assert result['model']['facets'][0]['values'] == ['0', '1', '2']
    scope = result['model']['source_scope']
    assert scope['sampled'] is True and scope['scanned_documents'] == 3
    assert scope['total_documents'] == 9 and scope['schema_complete'] is False
    assert scope['filter_visibility'] == 'unknown'
    assert 'documents' not in scope
    queries = [parse_qs(urlsplit(req.full_url).query) for req, _ in source.requests
               if '/documents?' in req.full_url]
    assert [q['limit'] for q in queries] == [['2'], ['1'], ['0']]


def test_exact_text_and_typed_metadata_are_separate_and_schema_compatible():
    raw = '  <p>Café e\u0301 🐘</p>\r\nsize: Large  '
    result = snapshot([dict(id=1, description=raw, title=' A title ', color=' Red ', amount=1)],
                      text_fields=['description', 'title'])
    assert [r['text'] for r in result['records']] == [raw, ' A title ']
    assert result['model']['assessment_scope'] == 'schema_only'
    assert result['model']['observation_period'] == 'unknown'
    assert result['model']['demand_unit'] == 'sampled_queries'
    assert result['model']['source_system'] == 'meilisearch'
    assert result['model']['synthetic'] is False
    assert result['model']['assignments'] == []
    assert {f['label'] for f in result['model']['facets']} == {'color', 'amount'}
    for facet in result['model']['facets']:
        assert isinstance(facet['key'], str) and isinstance(facet['label'], str)
        assert all(type(v) is str for v in facet['values'])
    for row in result['records']:
        signal = Signal.from_dict({k: row[k] for k in ('id', 'role', 'source', 'category', 'product_id', 'text')})
        assert Evidence.from_span(signal, 0, len(signal.text)).verify(signal)
        assert 'extractions' not in row and 'evidence' not in row
    benchmark(result['model'], result['records'])
    json.dumps(result, allow_nan=False)


def test_preserves_case_whitespace_types_null_missing_and_empty_arrays():
    result = snapshot([dict(id=1, mixed=['Red', 'red', ' Red ', '', 1, '1', 1.0, True, 'true', None]),
                       dict(id=2, mixed=None), dict(id=3), dict(id=4, mixed=[])])
    stats = field(result, '/mixed')
    assert stats['document_denominator'] == 4
    assert stats['missing_documents'] == 1 and stats['null_documents'] == 1
    assert stats['null_array_items'] == 1 and stats['empty_array_documents'] == 1
    assert stats['types'] == {'array': 2, 'null': 1}
    encoded = {json.dumps(v) for v in stats['observed_values']}
    assert {'1', '1.0', 'true', '"1"', '"true"'} <= encoded
    assert result['model']['facets'][0]['values'] == [' Red ', '1', 'Red', 'red', 'true']
    assert '' in stats['observed_values']
    assert result['manifest']['documents'][0]['metadata']['/mixed'][-1] is None


def test_nested_objects_and_variant_arrays_keep_ownership_and_literal_paths():
    variants = [dict(id='v1', color='red', size='small', description='variant one'),
                dict(id='v2', color='blue', size='large', description='variant two')]
    result = snapshot([dict(id=1, specs={'color': 'red'}, variants=variants,
                            **{'specs.color': 'literal', 'a/b~': 'escaped'})],
                      text_fields=['variants.description'])
    facets = {f['source_pointer']: f for f in result['model']['facets']}
    assert facets['/specs/color']['key'] != facets['/specs.color']['key']
    assert '/a~1b~0' in facets and '/variants' not in facets
    assert field(result, '/variants')['structured_array_documents'] == 1
    assert result['manifest']['documents'][0]['metadata']['/variants'] == variants
    assert not result['records']
    assert all('variant' not in f['source_pointer'] for f in facets.values())
    assert not result['model']['assignments']


def test_category_scopes_do_not_cross_heterogeneous_or_ambiguous_documents():
    result = snapshot([dict(id=1, group='Shoes', color='red'),
                       dict(id=2, group='Bags', color='blue'),
                       dict(id=3, group=['Shoes', 'Bags'], color='purple'),
                       dict(id=4, color='unknown'), dict(id=5, group=None, color='null')],
                      category_field='group')
    color = next(f for f in result['model']['facets'] if f['label'] == 'color')
    assert color['value_scopes'] == {'red': ['Shoes'], 'blue': ['Bags']}
    assert color['values'] == ['blue', 'red']
    assert result['model']['categories'] == ['Bags', 'Shoes']
    assert 'purple' in field(result, '/color')['observed_values']
    assert result['manifest']['coverage']['category_scope_counts'] == {
        'observed_single_category': 2, 'ambiguous_or_nonstring': 1, 'missing': 1, 'null': 1}
    assert result['manifest']['documents'][2]['category_scope'] is None


def test_selected_fields_report_omissions_and_do_not_remove_text_or_ids():
    result = snapshot([dict(id=1, description='exact', color='red', omitted='secret metadata',
                            specs={'size': 'S', 'weight': 2})], fields=['color', 'specs', 'unseen'])
    coverage = result['manifest']['coverage']
    assert '/omitted' in coverage['omitted_observed_fields']
    assert coverage['selected_fields'] == ['color', 'specs', 'unseen']
    assert coverage['fields_complete'] is False and coverage['schema_complete'] is False
    assert 'secret metadata' not in json.dumps(result)
    assert '/specs/size' in coverage['field_statistics']
    assert field(result, '/unseen')['missing_documents'] == 1
    assert len(result['records']) == 1 and result['records'][0]['text'] == 'exact'
    assert result['manifest']['documents'][0]['source_document_id'] == 1


def test_empty_selection_and_empty_index_do_not_fabricate_fields_or_text():
    result = snapshot([dict(id='a', color='red')], fields=[], text_fields=[])
    assert result['model']['facets'] == [] and result['records'] == []
    assert result['manifest']['documents'][0]['metadata'] == {}
    empty = adapter.read_meilisearch(config(), transport=Source(primary_key=None))
    assert empty['model']['facets'] == [] and empty['records'] == []
    assert empty['manifest']['coverage']['total_documents'] == 0
    assert empty['manifest']['coverage']['documents_complete'] is True
    assert empty['manifest']['coverage']['schema_complete'] is False


def test_text_coverage_preserves_empty_text_without_synthesizing_nontext():
    result = snapshot([dict(id=1, description=''), dict(id=2, description=None),
                       dict(id=3, description=['one', 'two']), dict(id=4)])
    assert [r['text'] for r in result['records']] == ['']
    assert result['manifest']['coverage']['text_fields']['description'] == {
        'records': 1, 'missing_documents': 1, 'null_documents': 1, 'nonstring_documents': 1}


def test_settings_are_configuration_not_product_facts_and_embedders_are_not_exported():
    settings = dict(filterableAttributes=['invented', {'attributePatterns': ['specs.*'],
                                                     'features': {'facetSearch': True}}],
                    searchableAttributes=['description'], displayedAttributes=['description'],
                    embedders={'x': {'apiKey': 'TOP_SECRET', 'url': 'https://secret.example/?key=TOP_SECRET'}})
    result = adapter.read_meilisearch(config(), transport=Source([dict(id=1, color='red')], settings=settings))
    assert [f['label'] for f in result['model']['facets']] == ['color']
    assert result['manifest']['settings']['filterableAttributes'] == settings['filterableAttributes']
    assert result['manifest']['storefront_filters'] == 'unknown'
    assert 'TOP_SECRET' not in json.dumps(result) and 'secret.example' not in json.dumps(result)


@pytest.mark.parametrize('documents', [[dict(description='missing')], [dict(id=None)],
    [dict(id='')], [dict(id=True)], [dict(id=-1)], [dict(id=1.5)], [dict(id={'raw': 'secret'})],
    [dict(id=1), dict(id=1)], [dict(id=1), dict(id='1')]])
def test_missing_invalid_or_duplicate_ids_fail_closed(documents):
    with pytest.raises(adapter.MeilisearchError, match='primary key|duplicate'):
        snapshot(documents, page_size=1)


@pytest.mark.parametrize('change', ['metadata', 'settings', 'count_page', 'count_final'])
def test_source_change_never_returns_consistent_snapshot(change):
    class Changing(Source):
        def response(self, request):
            value = deepcopy(super().response(request))
            path = request.full_url
            if change == 'metadata' and len(self.requests) > 2 and path.endswith('/products'):
                value['updatedAt'] = '2026-01-02T00:00:00Z'
            if change == 'settings' and len(self.requests) > 2 and path.endswith('/settings'):
                value['filterableAttributes'] = ['different']
            if change == 'count_page' and 'offset=1&' in path:
                value['total'] += 1
            if change == 'count_final' and 'limit=0' in path:
                value['total'] += 1
            return value
    with pytest.raises(adapter.MeilisearchError, match='changed'):
        adapter.read_meilisearch(config(page_size=1), transport=Changing([dict(id=1), dict(id=2)]))


@pytest.mark.parametrize('mutate', [lambda p: {**p, 'offset': 99}, lambda p: {**p, 'limit': True},
    lambda p: {**p, 'total': -1}, lambda p: {**p, 'results': []},
    lambda p: {**p, 'results': p['results'] * 2}, lambda p: {**p, 'results': [None]}])
def test_invalid_or_incomplete_pages_fail_closed(mutate):
    class Broken(Source):
        def response(self, request):
            page = super().response(request)
            return mutate(page) if '/documents?' in request.full_url else page
    with pytest.raises(adapter.MeilisearchError, match='page'):
        adapter.read_meilisearch(config(), transport=Broken([dict(id=1)]))


def test_authentication_is_resolved_only_in_fetch_and_not_exported(monkeypatch):
    monkeypatch.setenv('MEILI_TEST_KEY', 'PRIVATE_TOKEN')
    source = Source([dict(id=1, description='raw')])
    result = adapter.read_meilisearch(config(api_key_env='MEILI_TEST_KEY'), transport=source)
    assert all(req.get_header('Authorization') == 'Bearer PRIVATE_TOKEN' for req, _ in source.requests)
    serialized = json.dumps(result)
    assert 'PRIVATE_TOKEN' not in serialized and 'MEILI_TEST_KEY' not in serialized
    monkeypatch.delenv('MEILI_TEST_KEY')
    with pytest.raises(adapter.MeilisearchError, match='environment variable'):
        adapter.read_meilisearch(config(api_key_env='MEILI_TEST_KEY'), transport=source)


@pytest.mark.parametrize('status', [301, 302, 307, 308, 401, 403, 404, 429, 500, 503])
def test_http_errors_never_echo_body_or_headers(status, capsys):
    def failure(request, timeout):
        return status, b'{"message":"PRIVATE_TOKEN Authorization https://user:pass@host/"}'
    with pytest.raises(adapter.MeilisearchError) as error:
        adapter.read_meilisearch(config(), transport=failure)
    assert str(status) in str(error.value)
    assert 'PRIVATE_TOKEN' not in ''.join(traceback.format_exception(error.value))
    assert capsys.readouterr() == ('', '')


def test_transport_errors_are_sanitized_even_in_traceback():
    def failure(request, timeout):
        raise RuntimeError('PRIVATE_TOKEN https://user:pass@host/ Authorization: SECRET')
    with pytest.raises(adapter.MeilisearchError) as error:
        adapter.read_meilisearch(config(), transport=failure)
    message = ''.join(traceback.format_exception(error.value))
    assert 'PRIVATE_TOKEN' not in message and 'user:pass' not in message


@pytest.mark.parametrize('body', [b'PRIVATE_TOKEN', b'[]', b'null', b'{} trailing',
    b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1,"x":2}', br'{"x":"\ud800"}',
    b'{"x":"\xff"}', b'{"x":' + b'[' * 40 + b'0' + b']' * 40 + b'}'])
def test_invalid_json_and_excessive_depth_fail_safely(body):
    with pytest.raises(adapter.MeilisearchError, match='JSON') as error:
        adapter.read_meilisearch(config(), transport=lambda *args: (200, body))
    assert 'PRIVATE_TOKEN' not in str(error.value)


def test_response_total_node_and_call_budgets_are_enforced(monkeypatch):
    source = Source([dict(id=1)])
    monkeypatch.setattr(adapter, 'MAX_RESPONSE_BYTES', 50)
    with pytest.raises(adapter.MeilisearchError, match='size budget'):
        adapter.read_meilisearch(config(), transport=source)
    monkeypatch.setattr(adapter, 'MAX_RESPONSE_BYTES', 8000000)
    monkeypatch.setattr(adapter, 'MAX_TOTAL_BYTES', 250)
    with pytest.raises(adapter.MeilisearchError, match='size budget'):
        adapter.read_meilisearch(config(), transport=Source())
    monkeypatch.setattr(adapter, 'MAX_TOTAL_BYTES', 64000000)
    monkeypatch.setattr(adapter, 'MAX_NODES', 1)
    with pytest.raises(adapter.MeilisearchError, match='JSON'):
        adapter.read_meilisearch(config(), transport=Source())
    monkeypatch.setattr(adapter, 'MAX_NODES', 1000000)
    reader = adapter._Reader(adapter.validate_config(config()), Source())
    reader.calls = adapter.MAX_CALLS
    with pytest.raises(adapter.MeilisearchError, match='request budget'):
        reader.get()


def test_fingerprint_is_deterministic_and_changes_with_observed_inputs():
    docs = [dict(id=1, color='red')]
    first = snapshot(docs)
    assert first['manifest']['fingerprint'] == snapshot(docs)['manifest']['fingerprint']
    assert first['manifest']['fingerprint'] != snapshot([dict(id=1, color='blue')])['manifest']['fingerprint']
    assert first['manifest']['fingerprint'] != snapshot(docs, fields=[])['manifest']['fingerprint']
    source = Source(docs, settings={'filterableAttributes': []})
    assert first['manifest']['fingerprint'] != adapter.read_meilisearch(config(), transport=source)['manifest']['fingerprint']
    assert len(first['manifest']['fingerprint']) == 64


def test_actual_benchmark_schema_validation_preserves_typed_context_without_document_payload():
    result = snapshot([dict(id=1, category='Drills', mixed=[1, 1.0, True, '1', '', '  '],
                            description='PRIVATE_SOURCE_TEXT'),
                       dict(id=2, category='Saws', mixed=[False, 2]),
                       dict(id=3, category=['ambiguous'], mixed=[999])],
                      category_field='category')
    context = review_model_context(result['model'])
    facet, = context['facets']
    encoded = {json.dumps(v) for v in facet['typed_observed_values']}
    assert {'1', '1.0', 'true', 'false', '2', '"1"', '""', '"  "'} == encoded
    assert facet['typed_values_by_scope']['Saws'] == [2, False]
    assert 999 not in facet['typed_observed_values']
    assert facet['values'] == ['1']
    demand = dict(id='q', role='demand', source='queries', category='Catalog', text='18 volt drill')
    serialized = _validate(result['model'], [demand], dict(version=1, provider={}))
    assert 'PRIVATE_SOURCE_TEXT' not in serialized
    assert 'source_scope' in serialized and 'typed_observed_values' in serialized
    assert 'documents' not in context


@pytest.mark.parametrize('metadata', [dict(uid='wrong'), dict(uid='products', primaryKey=[]),
                                     dict(uid='products', primaryKey='id', createdAt='x')])
def test_malformed_index_metadata_has_safe_error(metadata):
    source = Source()
    source.metadata = metadata
    with pytest.raises(adapter.MeilisearchError, match='metadata'):
        adapter.read_meilisearch(config(), transport=source)


@pytest.mark.parametrize('returned', [(True, b'{}'), ('PRIVATE_TOKEN', b'{}'), (200, 'PRIVATE_TOKEN'), None])
def test_invalid_transport_contract_has_safe_error(returned):
    with pytest.raises(adapter.MeilisearchError) as error:
        adapter.read_meilisearch(config(), transport=lambda *args: returned)
    assert 'PRIVATE_TOKEN' not in str(error.value)


def test_enormous_timeout_is_rejected_without_overflow():
    with pytest.raises(adapter.MeilisearchError, match='timeout'):
        adapter.validate_config(config(timeout_seconds=10 ** 400))


def test_real_urllib_local_http_pagination_proxy_bypass_and_redirect_refusal(monkeypatch):
    seen = []
    source = Source([dict(id=i, description=f' Exact {i}\r\n') for i in range(3)])
    redirect = False

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            if redirect:
                self.send_response(302)
                self.send_header('Location', '/must-not-follow')
                self.end_headers()
                return
            request = adapter.Request('http://127.0.0.1' + self.path)
            body = json.dumps(source.response(request)).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:1')
    monkeypatch.setenv('HTTPS_PROXY', 'http://127.0.0.1:1')
    monkeypatch.setenv('NO_PROXY', '')
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        options = config(page_size=2)
        options['url'] = f'http://127.0.0.1:{server.server_port}'
        result = adapter.read_meilisearch(options)
        assert [r['text'] for r in result['records']] == [' Exact 0\r\n', ' Exact 1\r\n', ' Exact 2\r\n']
        assert len(seen) == 7
        redirect = True
        with pytest.raises(adapter.MeilisearchError):
            adapter.read_meilisearch(options)
        assert '/must-not-follow' not in seen and len(seen) == 8
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
