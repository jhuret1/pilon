"""Read-only Shopify Admin GraphQL import and offline PILON catalog adapter.

``complete`` describes traversal of the supplied products query and accessible
PRODUCT/PRODUCTVARIANT definitions, never taxonomy, storefront or publication
completeness. Pagination is not an atomic shop snapshot. No mutations are issued.

The model's categories/scopes are observed merchant productType strings. A
definition's existence is shop-wide; its applicability to individual products is
unknown. Empty definition scopes must not be mistaken for assigned values.
Only parent products enter ``assignments`` and returned ``catalog_records``.
Variants, variant_assignments and variant_records stay separate; their records
have role=external so the current product-only extraction loop cannot promote
variant evidence to a parent. Option domains describe possible variant values,
including unused values, not product assignments or available combinations.

Official shape references (2026-10):
https://shopify.dev/docs/api/admin-graphql/2026-10/queries/products
https://shopify.dev/docs/api/admin-graphql/2026-10/queries/metafieldDefinitions
https://shopify.dev/docs/api/admin-graphql/2026-10/objects/Product
https://shopify.dev/docs/apps/build/metafields/list-of-data-types
"""
from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re


PAGE_SIZE = 100
MAX_PAGES = 1000
MAX_REQUESTS = 10000
_PAGE_INFO = 'pageInfo { hasNextPage endCursor }'
_PRODUCTS = '''query PilonProducts($first: Int!, $after: String, $query: String!) {
  products(first: $first, after: $after, query: $query, sortKey: ID) {
    nodes { id title handle description productType vendor tags updatedAt
      options { id name values }
    }
    %s
  }
}''' % _PAGE_INFO
_DEFINITIONS = '''query PilonDefinitions($first: Int!, $after: String,
                                        $ownerType: MetafieldOwnerType!) {
  metafieldDefinitions(first: $first, after: $after, ownerType: $ownerType) {
    nodes { id ownerType namespace key name description type { name }
      validations { name value }
    }
    %s
  }
}''' % _PAGE_INFO
_METAFIELDS = '''query PilonMetafields($id: ID!, $first: Int!, $after: String) {
  node(id: $id) {
    ... on Product { metafields(first: $first, after: $after) {
      nodes { id namespace key type value } %s
    } }
    ... on ProductVariant { metafields(first: $first, after: $after) {
      nodes { id namespace key type value } %s
    } }
  }
}''' % (_PAGE_INFO, _PAGE_INFO)
_VARIANTS = '''query PilonVariants($id: ID!, $first: Int!, $after: String) {
  node(id: $id) { ... on Product {
    variants(first: $first, after: $after) {
      nodes { id title sku selectedOptions { name value } }
      %s
    }
  } }
}''' % _PAGE_INFO

_PRIMITIVES = frozenset({
    'single_line_text_field', 'multi_line_text_field', 'boolean',
    'number_integer', 'number_decimal', 'date', 'date_time', 'color',
    'url', 'id', 'language',
})
_LIST_PRIMITIVES = _PRIMITIVES - {'boolean', 'id', 'language', 'multi_line_text_field'}
_SCOPE_NOTES = {
    'category': 'Caller-declared analysis scope; product membership comes only from the supplied Shopify query.',
    'categories': 'Observed merchant productType strings, not the Shopify category taxonomy.',
    'scopes': 'Observed product types; empty definition scopes mean applicability is unknown, not assignment to all products.',
    'value_scopes': 'Product types where a value was observed; this does not establish coverage of every product of that type.',
    'variants': 'Variant values and evidence are separate; no variant value is promoted to a parent product assignment.',
    'options': 'Option domains can include unused values and do not prove inventory or variant combinations.',
    'inventory_products': 'Unique parent product IDs in this bounded query snapshot; variants never increase this denominator.',
    'window': 'Declared analysis window; current product fields are not proof of historical product state during that window.',
}


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Shopify ' + field + ' must be nonempty text')
    return value


def _nodes(connection):
    if not isinstance(connection, dict):
        raise ValueError('Shopify connection must be an object')
    nodes = connection.get('nodes')
    if nodes is None and isinstance(connection.get('edges'), list):
        nodes = [edge.get('node') if isinstance(edge, dict) else None
                 for edge in connection['edges']]
    if not isinstance(nodes, list) or any(not isinstance(node, dict) for node in nodes):
        raise ValueError('Shopify connection must contain node objects')
    return nodes


def _unique(nodes, key):
    seen = set()
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError('Shopify nodes must be objects')
        identity = key(node)
        if identity in seen:
            raise ValueError('Duplicate Shopify identity; import cannot establish completeness')
        seen.add(identity)
    return nodes


def _identity(node):
    return _text(node.get('id'), 'node ID')


def _field_identity(node):
    return (_text(node.get('namespace'), 'metafield namespace'),
            _text(node.get('key'), 'metafield key'))


def _options(product):
    options = product.get('options')
    if not isinstance(options, list):
        raise ValueError('Shopify options must be an untruncated array')
    _unique(options, lambda item: _text(item.get('name'), 'option name'))
    for option in options:
        values = option.get('values')
        if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
            raise ValueError('Shopify option values must be an untruncated string array')
    return options


def fetch_shopify(*, shop: str, token: str, api_version='2026-10', query: str='',
                  max_products: int=1000, request=None) -> dict:
    """Fetch a bounded, read-only snapshot; request returns decoded GraphQL JSON.

    Only a bare, single-label *.myshopify.com hostname is accepted. Errors never
    include credentials, remote messages or raw transport exceptions. HTTP retry
    policy belongs to .http.request_json. Malformed/duplicate/cyclic pages fail
    closed. Hitting the product bound is incomplete even on a terminal page.
    Initial implementation uses separate connections: product pages + each
    product's metafield/variant pages + each variant's metafield pages + both
    definition owner pages. It can be expensive on variant-heavy catalogs; all
    connections use at most 100 nodes/page, 1000 pages/connection and 10000 total
    requests. Hitting a safety guard raises rather than hiding missing data.
    """
    if not isinstance(shop, str) or not re.fullmatch(
            r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.myshopify\.com', shop):
        raise ValueError('Shopify shop must be an exact tenant.myshopify.com hostname')
    if not isinstance(api_version, str) or not re.fullmatch(r'[0-9]{4}-(?:0[1-9]|1[0-2])', api_version):
        raise ValueError('Shopify API version must be pinned as YYYY-MM')
    _text(token, 'token')
    if any(ord(char) < 33 or ord(char) == 127 for char in token):
        raise ValueError('Shopify token contains invalid characters')
    if not isinstance(query, str):
        raise ValueError('Shopify query must be text')
    if type(max_products) is not int or max_products < 1:
        raise ValueError('Shopify max_products must be a positive integer')
    if request is None:
        from .http import request_json
        request = request_json
    if not callable(request):
        raise ValueError('Shopify request must be callable')
    shop = shop.lower()
    url = f'https://{shop}/admin/api/{api_version}/graphql.json'
    headers = {'X-Shopify-Access-Token': token, 'Content-Type': 'application/json'}
    calls = 0

    def execute(document, variables):
        nonlocal calls
        if calls >= MAX_REQUESTS:
            raise ValueError('Shopify request safety bound reached; no complete snapshot')
        calls += 1
        try:
            response = request('POST', url, headers=headers,
                               json_body={'query': document, 'variables': variables})
        except Exception:
            raise ValueError('Shopify request failed; check access or retry the import') from None
        if not isinstance(response, dict) or response.get('errors'):
            raise ValueError('Shopify GraphQL query failed; no complete snapshot')
        if not isinstance(response.get('data'), dict):
            raise ValueError('Shopify GraphQL response is missing data')
        return response['data']

    def pages(document, variables, path, limit=None):
        result, seen, cursors = [], set(), set()
        cursor = None
        for _ in range(MAX_PAGES):
            first = min(PAGE_SIZE, limit - len(result)) if limit is not None else PAGE_SIZE
            data = execute(document, dict(variables, first=first, after=cursor))
            for part in path:
                data = data.get(part) if isinstance(data, dict) else None
            nodes = _nodes(data)
            if len(nodes) > first:
                raise ValueError('Shopify page exceeded the requested bound')
            info = data.get('pageInfo')
            if not isinstance(info, dict) or type(info.get('hasNextPage')) is not bool:
                raise ValueError('Shopify connection is missing pagination information')
            for node in nodes:
                identity = _identity(node)
                if identity in seen:
                    raise ValueError('Duplicate Shopify identity across pages')
                seen.add(identity)
                result.append(deepcopy(node))
            more, following = info['hasNextPage'], info.get('endCursor')
            if more:
                if not nodes or not isinstance(following, str) or not following or following in cursors:
                    raise ValueError('Shopify pagination did not advance')
                cursors.add(following)
            if limit is not None and len(result) >= limit:
                return result, False
            if not more:
                return result, True
            cursor = following
        raise ValueError('Shopify pagination safety bound reached; no complete snapshot')

    products, complete = pages(_PRODUCTS, {'query': query}, ('products',), max_products)
    variant_ids = set()
    for product in products:
        _options(product)
        fields, _ = pages(_METAFIELDS, {'id': product['id']}, ('node', 'metafields'))
        _unique(fields, _field_identity)
        product['metafields'] = {'nodes': fields, 'pageInfo': {'hasNextPage': False, 'endCursor': None}}
        variants, _ = pages(_VARIANTS, {'id': product['id']}, ('node', 'variants'))
        for variant in variants:
            if variant['id'] in variant_ids:
                raise ValueError('Duplicate Shopify variant across products')
            variant_ids.add(variant['id'])
            fields, _ = pages(_METAFIELDS, {'id': variant['id']}, ('node', 'metafields'))
            _unique(fields, _field_identity)
            variant['metafields'] = {'nodes': fields, 'pageInfo': {'hasNextPage': False, 'endCursor': None}}
        product['variants'] = {'nodes': variants, 'pageInfo': {'hasNextPage': False, 'endCursor': None}}
    definitions = []
    for owner in ('PRODUCT', 'PRODUCTVARIANT'):
        fields, _ = pages(_DEFINITIONS, {'ownerType': owner}, ('metafieldDefinitions',))
        _unique(fields, _field_identity)
        if any(field.get('ownerType') != owner for field in fields):
            raise ValueError('Shopify metafield definition owner type mismatch')
        definitions.extend(fields)
    return dict(source_system='shopify', shop=shop, api_version=api_version, query=query,
                max_products=max_products, products=products, definitions=definitions,
                complete=complete, incomplete_reasons=[] if complete else ['max_products_reached'],
                definitions_complete=True, product_count=len(products), variant_count=len(variant_ids),
                definition_count=len(definitions), request_count=calls,
                request_strategy='separate_product_and_variant_connections',
                request_bounds=dict(page_size=PAGE_SIZE, max_connection_pages=MAX_PAGES,
                                    max_requests=MAX_REQUESTS),
                fetched_at=datetime.now(timezone.utc).isoformat(),
                completeness_scope='query_matching_accessible_products_and_owner_definitions',
                atomic_snapshot=False, publication_status='not_published', filter_activation='not_implemented')


def _key(owner, kind, *parts):
    identity = json.dumps([owner, kind, *parts], ensure_ascii=False, separators=(',', ':'))
    slug = re.sub('[^a-z0-9]+', '_', '_'.join(parts).lower()).strip('_') or 'field'
    return f'shopify_{owner.lower()}_{kind}_{slug}_{sha256(identity.encode()).hexdigest()[:12]}'


def _supported(kind):
    return isinstance(kind, str) and (kind in _PRIMITIVES or
           (kind.startswith('list.') and kind[5:] in _LIST_PRIMITIVES))


def _values(kind, raw):
    """Decode only known primitive types; never stringify objects or references."""
    if not _supported(kind):
        return [], 'unsupported_type'
    if not isinstance(raw, str):
        return [], 'invalid_value'
    is_list = kind.startswith('list.')
    base = kind[5:] if is_list else kind
    try:
        items = json.loads(raw, parse_float=Decimal) if is_list else [raw]
        if not isinstance(items, list):
            raise ValueError
        result = []
        for item in items:
            if base == 'number_integer':
                if type(item) not in (str, int) or not re.fullmatch(r'-?[0-9]+', str(item)):
                    raise ValueError
                value = str(item)
            elif base == 'number_decimal':
                if type(item) not in (str, int, float, Decimal) or not Decimal(str(item)).is_finite():
                    raise ValueError
                value = str(item)
            elif base == 'boolean':
                if item not in ('true', 'false'):
                    raise ValueError
                value = item
            else:
                if not isinstance(item, str):
                    raise ValueError
                value = item
            if value.strip() and value not in result:
                result.append(value)
        return result, 'supported' if result else 'empty'
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        return [], 'invalid_value'


def build_catalog(snapshot, *, category: str, window_start: str, window_end: str) -> tuple[dict, list[dict], dict]:
    """Return (model, product catalog records, manifest), without network or writes.

    Raw metafields and definitions are retained, including unsupported/unassigned
    fields. Values are nonempty strings with exact, case-preserving domains.
    List-valued product assignments use an array of strings in one assignment
    (the loop supports JSON values), avoiding false conflicting scalar claims.
    Proof offsets index unchanged field text; list proofs quote the original JSON
    array, while the value is its explicitly decoded primitive element.
    The snapshot must include its bare shop hostname. Normalized IDs are
    ``<shop>/<Shopify GID>``; api_product_id/api_variant_id retain native IDs.
    """
    _text(category, 'category')
    for value in (window_start, window_end):
        if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            raise ValueError('Shopify observation window must use YYYY-MM-DD')
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError('Shopify observation window must use valid dates') from None
    if window_end < window_start:
        raise ValueError('Shopify observation window is reversed')
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('products'), list):
        raise ValueError('Shopify snapshot must contain products')
    if not isinstance(snapshot.get('definitions'), list):
        raise ValueError('Shopify snapshot must contain separate metafield definitions')
    shop = _text(snapshot.get('shop'), 'snapshot shop').lower()
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com', shop):
        raise ValueError('Shopify snapshot shop must be an exact tenant.myshopify.com hostname')

    def entity_id(raw_id):
        return shop + '/' + raw_id

    products = _unique(deepcopy(snapshot['products']), _identity)
    definitions = _unique(deepcopy(snapshot['definitions']),
                          lambda item: (_text(item.get('ownerType'), 'definition owner'), *_field_identity(item)))
    reasons = list(snapshot.get('incomplete_reasons', []))
    if snapshot.get('complete') is not True:
        reasons.append('snapshot_incomplete')
    if snapshot.get('definitions_complete') is not True:
        reasons.append('definitions_completeness_unknown')
    if 'max_products' in snapshot:
        bound = snapshot['max_products']
        if type(bound) is not int or bound < 1:
            raise ValueError('Shopify snapshot max_products must be a positive integer')
        if len(products) >= bound:
            reasons.append('max_products_reached')
    facets, records, assignments, variant_records, variant_assignments = {}, [], [], [], []
    variants, fields, option_domains = [], [], []
    categories = sorted({_text(p['productType'], 'product type') for p in products if p.get('productType')})

    def connection(node, name):
        raw = node.get(name)
        if raw is None:
            reasons.append('missing_' + name + '_connection')
            return []
        nodes = _nodes(raw)
        info = raw.get('pageInfo')
        if not isinstance(info, dict) or info.get('hasNextPage') is not False:
            reasons.append('incomplete_' + name + '_connection')
        return _unique(nodes, _identity)

    def facet(key, label, owner, **metadata):
        if key not in facets:
            facets[key] = dict(key=key, label=label, values=[], scopes=[], value_scopes={},
                               observed_scopes=[], owner_type=owner, aliases=[], **metadata)
        return facets[key]

    def observe(item, values, product_type):
        if product_type and product_type not in item['observed_scopes']:
            item['observed_scopes'].append(product_type)
        for value in values:
            if value not in item['values']:
                item['values'].append(value)
            refs = item['value_scopes'].setdefault(value, [])
            if product_type and product_type not in refs:
                refs.append(product_type)

    def record(product, owner_id, owner, field, raw, label=None, values=()):
        if not isinstance(raw, str):
            raise ValueError('Shopify evidence field must be text')
        if not raw.strip():
            return []
        row = dict(id=entity_id(owner_id) + '/' + field, role='catalog' if owner == 'PRODUCT' else 'external',
                   source='shopify', source_system='shopify', category=category,
                   product_id=entity_id(product['id']), api_product_id=product['id'],
                   owner_type=owner, source_field=field,
                   product_type=product.get('productType', ''), asset_type='text', text=raw)
        if owner == 'PRODUCTVARIANT':
            row.update(variant_id=entity_id(owner_id), api_variant_id=owner_id)
        proof = dict(record_id=row['id'], product_id=entity_id(product['id']), source=row['source'],
                     quote=raw, start=0, end=len(raw), asset_type='text',
                     grounding_status='exact_source_verified', extraction_method='shopify_field')
        if owner == 'PRODUCTVARIANT':
            proof['variant_id'] = entity_id(owner_id)
        row['evidence'] = [proof] if raw else []
        if label is not None:
            row['extractions'] = [dict(label=label, value=value, quote=raw, start=0, end=len(raw))
                                  for value in values]
        (records if owner == 'PRODUCT' else variant_records).append(row)
        return row['evidence']

    def assign(product, owner_id, owner, item, values, evidence, multiple=False):
        if not values:
            return
        entry = dict(product_id=entity_id(product['id']), api_product_id=product['id'], fact_key=item['key'],
                     value=list(values) if multiple else values[0], evidence=deepcopy(evidence),
                     status='observed', owner_type=owner)
        if owner == 'PRODUCTVARIANT':
            entry.update(variant_id=entity_id(owner_id), api_variant_id=owner_id)
        (assignments if owner == 'PRODUCT' else variant_assignments).append(entry)

    for definition in definitions:
        owner = definition['ownerType']
        if owner not in ('PRODUCT', 'PRODUCTVARIANT'):
            raise ValueError('Unsupported Shopify definition owner')
        namespace, name = _field_identity(definition)
        kind = definition.get('type', {}).get('name') if isinstance(definition.get('type'), dict) else None
        facet(_key(owner, 'metafield', namespace, name), _text(definition.get('name'), 'definition name'), owner,
              namespace=namespace, metafield_key=name, metafield_type=kind,
              definition=definition.get('description') or '', definition_id=definition.get('id'),
              schema_status='existing_definition', scope_status='definition_applicability_unknown',
              value_status='supported' if _supported(kind) else 'unsupported_type')

    def metafields(product, node, owner):
        nodes = _unique(connection(node, 'metafields'), _field_identity)
        for field in nodes:
            namespace, name = _field_identity(field)
            kind, raw = field.get('type'), field.get('value')
            key = _key(owner, 'metafield', namespace, name)
            item = facet(key, name, owner, namespace=namespace, metafield_key=name,
                         metafield_type=kind, schema_status='observed_without_definition',
                         scope_status='observed_product_types',
                         value_status='supported' if _supported(kind) else 'unsupported_type')
            values, status = _values(kind, raw)
            if item['metafield_type'] != kind:
                values, status = [], 'definition_type_mismatch'
            fields.append(dict(owner_type=owner, owner_id=entity_id(node['id']),
                               product_id=entity_id(product['id']), api_product_id=product['id'],
                               fact_key=key, status=status, raw=deepcopy(field)))
            if status in ('invalid_value', 'definition_type_mismatch'):
                reasons.append(status)
            if status == 'supported':
                observe(item, values, product.get('productType', ''))
                proof = record(product, node['id'], owner, key, raw, item['label'], values)
                assign(product, node['id'], owner, item, values, proof, kind.startswith('list.'))

    for product in products:
        product_type = product.get('productType', '')
        record(product, product['id'], 'PRODUCT', 'title', product.get('title', ''), label='Title')
        if 'description' in product:
            record(product, product['id'], 'PRODUCT', 'description', product['description'])
        for source, key, label in (('productType', 'product_type', 'Product type'),
                                   ('vendor', 'vendor', 'Vendor'), ('tags', 'tags', 'Tags')):
            raw = product.get(source, [] if source == 'tags' else '')
            values = raw if source == 'tags' else [raw]
            if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                raise ValueError('Shopify product attributes must contain strings')
            values = list(dict.fromkeys(v for v in values if v.strip()))
            item = facet(key, label, 'PRODUCT', schema_status='existing_builtin',
                         scope_status='observed_product_types')
            observe(item, values, product_type)
            if values:
                text = json.dumps(raw, ensure_ascii=False) if source == 'tags' else raw
                proof = record(product, product['id'], 'PRODUCT', source, text, label, values)
                assign(product, product['id'], 'PRODUCT', item, values, proof, source == 'tags')
        for option in _options(product):
            item = facet(_key('PRODUCTVARIANT', 'option', option['name']), option['name'], 'PRODUCTVARIANT',
                         option_name=option['name'], schema_status='existing_option',
                         scope_status='observed_product_types')
            values = list(dict.fromkeys(v for v in option['values'] if v.strip()))
            observe(item, values, product_type)
            option_domains.append(dict(product_id=entity_id(product['id']), api_product_id=product['id'],
                                       fact_key=item['key'], values=values,
                                       assignment_status='domain_only'))
        metafields(product, product, 'PRODUCT')
        for variant in connection(product, 'variants'):
            variants.append(dict(product_id=entity_id(product['id']), variant_id=entity_id(variant['id']),
                                 api_product_id=product['id'], api_variant_id=variant['id'], raw=deepcopy(variant)))
            selections = variant.get('selectedOptions')
            if not isinstance(selections, list):
                raise ValueError('Shopify variant selectedOptions must be an array')
            _unique(selections, lambda item: _text(item.get('name'), 'selected option name'))
            for option in selections:
                name, value = option['name'], _text(option.get('value'), 'selected option value')
                item = facet(_key('PRODUCTVARIANT', 'option', name), name, 'PRODUCTVARIANT',
                             option_name=name, schema_status='existing_option',
                             scope_status='observed_product_types')
                observe(item, [value], product_type)
                proof = record(product, variant['id'], 'PRODUCTVARIANT', item['key'], value, name, [value])
                assign(product, variant['id'], 'PRODUCTVARIANT', item, [value], proof)
            metafields(product, variant, 'PRODUCTVARIANT')
    _unique(variants, lambda item: item['variant_id'])
    for item in facets.values():
        for name in ('values', 'observed_scopes'):
            item[name].sort()
        for refs in item['value_scopes'].values():
            refs.sort()
        if item['schema_status'] not in ('existing_definition', 'existing_builtin'):
            item['scopes'] = list(item['observed_scopes'])
    manifest = {name: deepcopy(snapshot[name]) for name in
                ('shop', 'api_version', 'query', 'max_products', 'fetched_at', 'request_count',
                 'request_strategy', 'request_bounds') if name in snapshot}
    manifest.update(source_system='shopify', complete=not reasons,
                    incomplete_reasons=sorted(set(reasons)), inventory_products=len(products),
                    inventory_variants=len(variants), definition_count=len(definitions),
                    catalog_records=len(records), variant_records=len(variant_records),
                    unsupported_metafields=sum(f['status'] == 'unsupported_type' for f in fields),
                    taxonomy_complete=False, category_taxonomy_available=False, category=category,
                    window_start=window_start, window_end=window_end,
                    scope_notes=deepcopy(_SCOPE_NOTES), atomic_snapshot=False,
                    publication_status='not_published', filter_activation='not_implemented')
    model = dict(version='shopify-catalog-v1', source_system='shopify', category=category,
                 window_start=window_start, window_end=window_end, assessment_scope='schema_only',
                 categories=categories, facets=sorted(facets.values(), key=lambda item: item['key']),
                 assignments=assignments, variant_assignments=variant_assignments,
                 variants=variants, variant_records=variant_records, option_domains=option_domains,
                 metafield_definitions=definitions, metafields=fields,
                 inventory_products=len(products), inventory_variants=len(variants),
                 product_ids=[entity_id(p['id']) for p in products], scope_notes=deepcopy(_SCOPE_NOTES),
                 complete=manifest['complete'], taxonomy_complete=False,
                 publication_status='not_published', filter_activation='not_implemented')
    return model, records, manifest
