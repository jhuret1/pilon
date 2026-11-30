from copy import deepcopy
import json
import socket

import pytest

from pilon.commerce import shopify
from pilon.loop.benchmark import benchmark
from pilon.loop.extraction import extract
from pilon.model_review import _validate, validate_response


SHOP = 'example-store.myshopify.com'
SCOPE = dict(category='Declared scope', window_start='2026-11-01', window_end='2026-11-30')


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Live network is forbidden in connector tests')
    monkeypatch.setattr(socket, 'create_connection', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)


def connection(nodes=(), more=False, cursor=None):
    return dict(nodes=deepcopy(list(nodes)), pageInfo=dict(hasNextPage=more, endCursor=cursor))


def metafield(number, name='material', value='Cotton', kind='single_line_text_field', namespace='custom'):
    return dict(id=f'gid://shopify/Metafield/{number}', namespace=namespace, key=name, type=kind, value=value)


def definition(number, name='material', kind='single_line_text_field', owner='PRODUCT', namespace='custom'):
    return dict(id=f'gid://shopify/MetafieldDefinition/{number}', namespace=namespace, key=name,
                type=dict(name=kind), name=name.title(), ownerType=owner, description='', validations=[])


def variant(number=1, color='Red', fields=()):
    return dict(id=f'gid://shopify/ProductVariant/{number}', title=color, sku=f'SKU-{number}',
                selectedOptions=[dict(name='Color', value=color)], metafields=connection(fields))


def product(number=1, product_type='Shirts', fields=(), variants=()):
    return dict(id=f'gid://shopify/Product/{number}', title=f'Product {number}', handle=f'product-{number}',
                description='Été 🌿\nMaterial: Cotton', vendor='Maker', productType=product_type,
                tags=['Summer'], options=[dict(id=f'option-{number}', name='Color', values=['Red', 'Blue', 'Unused'])],
                metafields=connection(fields), variants=connection(variants))


def snapshot(products=None, definitions=None, **metadata):
    return dict(shop=SHOP, source_system='shopify', api_version='2026-10', query='vendor:Maker',
                complete=True, definitions_complete=True,
                products=[product()] if products is None else products,
                definitions=[] if definitions is None else definitions, **metadata)


class ShopifyRequest:
    """One-node pages force every connection type through the cursor path."""
    def __init__(self, data):
        self.data = deepcopy(data)
        self.calls = []

    def __call__(self, method, url, *, headers, json_body):
        self.calls.append(dict(method=method, url=url, headers=deepcopy(headers), body=deepcopy(json_body)))
        document, variables = json_body['query'], json_body['variables']
        nodes = self.data['products']
        if 'query PilonProducts' in document:
            result = [{k: v for k, v in node.items() if k not in ('metafields', 'variants')} for node in nodes]
            path = 'products'
        elif 'query PilonDefinitions' in document:
            result = [node for node in self.data['definitions'] if node['ownerType'] == variables['ownerType']]
            path = 'metafieldDefinitions'
        else:
            all_nodes = nodes + [v for p in nodes for v in p['variants']['nodes']]
            node = next(node for node in all_nodes if node['id'] == variables['id'])
            path = 'variants' if 'query PilonVariants' in document else 'metafields'
            result = node[path]['nodes']
            if path == 'variants':
                result = [{k: v for k, v in item.items() if k != 'metafields'} for item in result]
        start = int(variables['after'] or '0')
        page = result[start:start + 1]
        payload = connection(page, start + len(page) < len(result), str(start + len(page)))
        return dict(data={path: payload} if path in ('products', 'metafieldDefinitions') else {'node': {path: payload}})


def fetch(request, **kwargs):
    return shopify.fetch_shopify(shop=SHOP, token='fake-secret', request=request, **kwargs)


def find_facet(model, name, owner='PRODUCT', namespace='custom'):
    return next(f for f in model['facets'] if f.get('metafield_key') == name
                and f['owner_type'] == owner and f['namespace'] == namespace)


def test_fetch_pages_products_definitions_and_every_nested_connection():
    data = snapshot([
        product(fields=[metafield(1), metafield(2, 'finish', 'Soft')],
                variants=[variant(1, fields=[metafield(3), metafield(4, 'weight', '2', 'number_integer')]), variant(2)]),
        product(2),
    ], [definition(1), definition(2, 'unused'), definition(3, owner='PRODUCTVARIANT')])
    request = ShopifyRequest(data)
    result = fetch(request, query='product_type:Shirts')
    assert result['complete'] is True
    assert result['definitions_complete'] is True
    assert [p['id'] for p in result['products']] == [p['id'] for p in data['products']]
    assert len(result['products'][0]['metafields']['nodes']) == 2
    assert len(result['products'][0]['variants']['nodes']) == 2
    assert len(result['products'][0]['variants']['nodes'][0]['metafields']['nodes']) == 2
    assert result['definitions'] == data['definitions']
    assert result['request_count'] == len(request.calls)
    assert 'fake-secret' not in json.dumps(result)
    for call in request.calls:
        assert call['method'] == 'POST'
        assert call['url'] == f'https://{SHOP}/admin/api/2026-10/graphql.json'
        assert call['headers']['X-Shopify-Access-Token'] == 'fake-secret'
        assert call['body']['query'].startswith('query ')
        assert 'mutation' not in call['body']['query']
        assert 'options(first' not in call['body']['query']
        assert 1 <= call['body']['variables']['first'] <= 100
        if 'query PilonProducts' in call['body']['query']:
            assert call['body']['variables']['query'] == 'product_type:Shirts'
    assert {c['body']['variables']['ownerType'] for c in request.calls
            if 'ownerType' in c['body']['variables']} == {'PRODUCT', 'PRODUCTVARIANT'}


@pytest.mark.parametrize('count', [1, 2])
def test_product_bound_is_explicitly_incomplete_even_at_terminal_page(count):
    request = ShopifyRequest(snapshot([product(i) for i in range(count)]))
    result = fetch(request, max_products=1)
    assert len(result['products']) == 1
    assert result['complete'] is False
    assert result['incomplete_reasons'] == ['max_products_reached']
    assert result['definitions_complete'] is True


@pytest.mark.parametrize('shop', ['store', 'myshopify.com', 'https://a.myshopify.com', 'a.myshopify.com:443',
    'a.b.myshopify.com', 'a.myshopify.com/', 'a.myshopify.com.evil.test', 'a.myshopify.com@evil.test',
    '-a.myshopify.com', 'a_.myshopify.com', 'a.myshopify.com\n', 'a' * 64 + '.myshopify.com'])
def test_rejects_endpoints_before_request(shop):
    with pytest.raises(ValueError, match='hostname'):
        shopify.fetch_shopify(shop=shop, token='fake', request=lambda *a, **k: pytest.fail('Unexpected request'))


@pytest.mark.parametrize('version', ['latest', 'unstable', '2026-1', '2026-00', '2026-13', '2026-10/path', '2026-10\n'])
def test_version_pin_validation(version):
    with pytest.raises(ValueError, match='YYYY-MM'):
        fetch(None, api_version=version)


@pytest.mark.parametrize('bound', [0, -1, True, 1.5, '10'])
def test_product_bound_validation(bound):
    with pytest.raises(ValueError, match='max_products'):
        fetch(None, max_products=bound)


@pytest.mark.parametrize('payload', [dict(errors=[dict(message='fake-secret', extensions=dict(code='THROTTLED'))]),
    dict(data=dict(products=connection()), errors=[dict(message='fake-secret')]), {}, None])
def test_graphql_failures_do_not_export_response_or_token(payload):
    with pytest.raises(ValueError) as error:
        fetch(lambda *args, **kwargs: payload)
    assert 'fake-secret' not in str(error.value)


def test_transport_error_is_safe_and_not_retried():
    calls = []
    def request(*args, **kwargs):
        calls.append(1)
        raise RuntimeError('fake-secret request and response')
    with pytest.raises(ValueError, match='request failed') as error:
        fetch(request)
    assert 'fake-secret' not in str(error.value)
    assert error.value.__suppress_context__
    assert calls == [1]


@pytest.mark.parametrize('payload', [connection([], True, 'x'), connection([product()], True, None),
    dict(nodes=[product()]), connection([product(), product()], False)])
def test_invalid_or_duplicate_product_pages_fail_closed(payload):
    with pytest.raises(ValueError):
        fetch(lambda *args, **kwargs: dict(data=dict(products=payload)))


def test_cursor_cycle_and_duplicate_across_pages_are_guarded():
    calls = []
    def request(*args, **kwargs):
        calls.append(1)
        return dict(data=dict(products=connection([product(len(calls))], True, 'same-cursor')))
    with pytest.raises(ValueError, match='did not advance'):
        fetch(request)
    assert len(calls) == 2
    with pytest.raises(ValueError, match='Duplicate'):
        fetch(ShopifyRequest(snapshot([product(), product()])))


def test_nested_page_guard_and_request_bound(monkeypatch):
    request = ShopifyRequest(snapshot([product(fields=[metafield(1), metafield(2, 'unused')])]))
    monkeypatch.setattr(shopify, 'MAX_PAGES', 1)
    with pytest.raises(ValueError, match='pagination safety bound'):
        fetch(request)
    monkeypatch.setattr(shopify, 'MAX_REQUESTS', 1)
    with pytest.raises(ValueError, match='request safety bound'):
        fetch(ShopifyRequest(snapshot()))


def test_default_transport_is_lazy_and_injectable(monkeypatch):
    from pilon.commerce import http
    request = ShopifyRequest(snapshot([]))
    monkeypatch.setattr(http, 'request_json', request)
    result = fetch(None)
    assert result['complete'] is True
    assert result['products'] == []
    assert len(request.calls) == 3


def test_model_keeps_empty_definitions_and_passes_model_review_contract():
    data = snapshot(definitions=[definition(1, 'certification'), definition(2, 'variant_note', owner='PRODUCTVARIANT')])
    model, records, manifest = shopify.build_catalog(data, **SCOPE)
    field = find_facet(model, 'certification')
    assert field['values'] == [] and field['scopes'] == []
    assert field['schema_status'] == 'existing_definition'
    assert find_facet(model, 'variant_note', 'PRODUCTVARIANT')['values'] == []
    assert model['source_system'] == manifest['source_system'] == 'shopify'
    demand = dict(id='d1', source='search', role='demand', category=SCOPE['category'], text='Certification')
    _validate(model, [demand], dict(version=1, provider={}, benchmark=dict(max_model_chars=100000)))
    response = dict(record_id='d1', interpretation='Needs certification', criteria=[dict(
        label='Certification', value=None, assessment='attribute_gap', quote='Certification', start=0, end=13,
        rationale='Missing field', fact_key=None, matched_value=None, proposed_key='certification', category_refs=[])])
    reviewed, invalid = validate_response(model, demand, response)
    assert invalid == 1
    assert reviewed['criteria'][0]['assessment'] == 'unresolved'
    assert all(not facet['aliases'] for facet in model['facets'])
    assert manifest['complete'] and not manifest['taxonomy_complete']
    assert records and model['categories'] == ['Shirts']


def test_assignments_and_exact_description_proofs_integrate_with_extraction():
    original = snapshot([product(fields=[metafield(1)])], [definition(1)])
    unchanged = deepcopy(original)
    model, records, manifest = shopify.build_catalog(original, **SCOPE)
    assert original == unchanged
    assert manifest['inventory_products'] == model['inventory_products'] == 1
    desc = next(r for r in records if r['source_field'] == 'description')
    assert desc['text'] == 'Été 🌿\nMaterial: Cotton'
    assert desc['api_product_id'] == original['products'][0]['id']
    assert desc['product_id'].startswith(SHOP + '/')
    by_id = {r['id']: r for r in records}
    for row in records:
        for proof in row['evidence']:
            assert proof['quote'] == row['text'][proof['start']:proof['end']]
    for assignment in model['assignments']:
        for proof in assignment['evidence']:
            assert proof['quote'] == by_id[proof['record_id']]['text'][proof['start']:proof['end']]
    candidate = dict(key='material', label='Material', category=SCOPE['category'])
    result = extract(candidate, [desc], model=model, exhaustive=True)
    assert result['assignments'][0]['value'] == 'Cotton'
    proof = result['assignments'][0]['evidence'][0]
    assert proof['start'] == len('Été 🌿\n')
    assert proof['quote'] == desc['text'][proof['start']:proof['end']]
    assert manifest['publication_status'] == 'not_published'


def test_variants_and_option_domains_never_become_parent_assignments_or_evidence():
    data = snapshot([
        product(1, fields=[metafield(1, 'material', 'Cotton')],
                variants=[variant(1, 'Red', [metafield(2, 'material', 'Wool')]), variant(2, 'Blue')]),
        product(2, 'Hats'),
    ], [definition(1), definition(2, owner='PRODUCTVARIANT')])
    model, records, manifest = shopify.build_catalog(data, **SCOPE)
    product_field = find_facet(model, 'material')
    variant_field = find_facet(model, 'material', 'PRODUCTVARIANT')
    assert product_field['key'] != variant_field['key']
    assert product_field['values'] == ['Cotton']
    assert variant_field['values'] == ['Wool']
    assert variant_field['value_scopes'] == {'Wool': ['Shirts']}
    assert len(model['variants']) == manifest['inventory_variants'] == 2
    assert model['inventory_products'] == manifest['inventory_products'] == 2
    assert all(a['owner_type'] == 'PRODUCT' for a in model['assignments'])
    assert all(a['value'] != 'Wool' for a in model['assignments'])
    assert all(r['owner_type'] == 'PRODUCT' for r in records)
    assert all(r['role'] == 'external' for r in model['variant_records'])
    wool = next(a for a in model['variant_assignments'] if a['value'] == 'Wool')
    assert wool['variant_id'].endswith('/ProductVariant/1')
    assert wool['api_product_id'] == 'gid://shopify/Product/1'
    assert all(r['text'] != 'Wool' for r in records)
    assert any('Unused' in d['values'] for d in model['option_domains'])
    assert all(a['value'] != 'Unused' for a in model['variant_assignments'])
    assert model['scope_notes']['variants']
    demand = dict(id='d1', source='search', role='demand', category=SCOPE['category'],
                  date=SCOPE['window_end'], text='Material', query_class='Shirts')
    assert benchmark(model, records + [demand])['metrics']['inventory_products'] is None
    product_model = dict(model, assessment_scope='product_assignments')
    assert benchmark(product_model, records + [demand])['metrics']['inventory_products'] == 2


@pytest.mark.parametrize('kind, raw, expected, status', [
    ('single_line_text_field', 'Cotton', ['Cotton'], 'supported'),
    ('boolean', 'true', ['true'], 'supported'),
    ('number_integer', '42', ['42'], 'supported'),
    ('number_decimal', '2.300', ['2.300'], 'supported'),
    ('list.single_line_text_field', '["Cotton", "Café\\nbleu", "Cotton"]', ['Cotton', 'Café\nbleu'], 'supported'),
    ('list.number_integer', '[1, 2]', ['1', '2'], 'supported'),
    ('list.number_decimal', '[1.234567890123456789]', ['1.234567890123456789'], 'supported'),
    ('list.single_line_text_field', '[]', [], 'empty'),
    ('single_line_text_field', '  ', [], 'empty'),
    ('json', '{"x":"Cotton"}', [], 'unsupported_type'),
    ('product_reference', 'gid://shopify/Product/1', [], 'unsupported_type'),
    ('list.metaobject_reference', '["gid://shopify/Metaobject/1"]', [], 'unsupported_type'),
    ('dimension', '{"value":10,"unit":"cm"}', [], 'unsupported_type'),
    ('rich_text_field', '{"type":"root"}', [], 'unsupported_type'),
    ('list.boolean', '[true]', [], 'unsupported_type'),
    ('list.single_line_text_field', '[{"x":1}]', [], 'invalid_value'),
    ('list.single_line_text_field', '["Cotton", null]', [], 'invalid_value'),
    ('list.single_line_text_field', 'broken', [], 'invalid_value'),
    ('number_decimal', 'NaN', [], 'invalid_value'),
    ('boolean', 'TRUE', [], 'invalid_value'),
])
def test_metafield_type_boundary_retains_raw_without_fabricated_values(kind, raw, expected, status):
    data = snapshot([product(fields=[metafield(1, kind=kind, value=raw)])], [definition(1, kind=kind)])
    model, records, manifest = shopify.build_catalog(data, **SCOPE)
    field = find_facet(model, 'material')
    assert field['values'] == sorted(expected)
    assert model['metafields'][0]['status'] == status
    assert model['metafields'][0]['raw']['value'] == raw
    assigned = [a for a in model['assignments'] if a['fact_key'] == field['key']]
    assert bool(assigned) == bool(expected)
    if expected:
        assert assigned[0]['value'] == (expected if kind.startswith('list.') else expected[0])
        proof = assigned[0]['evidence'][0]
        assert proof['quote'] == raw
        assert proof['quote'] == next(r for r in records if r['id'] == proof['record_id'])['text']
    assert manifest['complete'] == (status != 'invalid_value')


def test_empty_description_is_not_emitted_but_empty_definition_remains():
    p = product(fields=[metafield(1, value='')])
    p['description'] = ' \n '
    model, records, manifest = shopify.build_catalog(snapshot([p], [definition(1)]), **SCOPE)
    assert all(r['text'].strip() for r in records)
    assert any(r['source_field'] == 'title' for r in records)
    assert not any(r['source_field'] == 'description' for r in records)
    assert find_facet(model, 'material')['values'] == []
    assert model['inventory_products'] == 1
    assert manifest['complete']


@pytest.mark.parametrize('part', ['metafields', 'variants', 'variant_metafields', 'missing_metafields', 'definitions'])
def test_normalized_manifest_never_hides_nested_incompleteness(part):
    data = snapshot([product(variants=[variant()])])
    if part == 'definitions':
        del data['definitions_complete']
    elif part == 'missing_metafields':
        del data['products'][0]['metafields']
    elif part == 'variant_metafields':
        data['products'][0]['variants']['nodes'][0]['metafields']['pageInfo']['hasNextPage'] = True
    else:
        data['products'][0][part]['pageInfo']['hasNextPage'] = True
    model, _, manifest = shopify.build_catalog(data, **SCOPE)
    assert not model['complete'] and not manifest['complete']
    assert manifest['incomplete_reasons']


def test_normalized_manifest_enforces_declared_product_bound():
    model, _, manifest = shopify.build_catalog(snapshot(max_products=1), **SCOPE)
    assert not model['complete'] and not manifest['complete']
    assert 'max_products_reached' in manifest['incomplete_reasons']


def test_stable_keys_separate_colliding_namespaces_owners_and_option_names():
    data = snapshot([product(fields=[metafield(1, 'a_b', namespace='x'), metafield(2, 'b', namespace='x_a')])],
                    [definition(1, 'a_b', namespace='x'), definition(2, 'b', namespace='x_a')])
    model, _, _ = shopify.build_catalog(data, **SCOPE)
    keys = [f['key'] for f in model['facets']]
    assert len(keys) == len(set(keys))
    assert find_facet(model, 'a_b', namespace='x')['key'] != find_facet(model, 'b', namespace='x_a')['key']
    data['definitions'].reverse()
    other, _, _ = shopify.build_catalog(data, **SCOPE)
    assert model['facets'] == other['facets']


@pytest.mark.parametrize('kind', ['product', 'definition', 'metafield', 'variant'])
def test_duplicate_normalized_identities_fail_closed(kind):
    data = snapshot([product(fields=[metafield(1)], variants=[variant()])], [definition(1)])
    target = {'product': data['products'], 'definition': data['definitions'],
              'metafield': data['products'][0]['metafields']['nodes'],
              'variant': data['products'][0]['variants']['nodes']}[kind]
    target.append(deepcopy(target[0]))
    with pytest.raises(ValueError, match='Duplicate'):
        shopify.build_catalog(data, **SCOPE)


def test_source_ids_are_tenant_namespaced_and_input_secrets_are_not_copied():
    data = snapshot(token='never-export-me')
    left, records, manifest = shopify.build_catalog(data, **SCOPE)
    data['shop'] = 'other-store.myshopify.com'
    right, other_records, _ = shopify.build_catalog(data, **SCOPE)
    assert set(left['product_ids']).isdisjoint(right['product_ids'])
    assert {r['id'] for r in records}.isdisjoint(r['id'] for r in other_records)
    assert 'never-export-me' not in json.dumps([left, records, manifest])


@pytest.mark.parametrize('override', [dict(category=''), dict(window_start='2026-02-30'),
    dict(window_end='2026-10-01'), dict(window_start='20261101')])
def test_declared_scope_validation(override):
    with pytest.raises(ValueError):
        shopify.build_catalog(snapshot(), **dict(SCOPE, **override))
