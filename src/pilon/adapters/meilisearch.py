"""Read-only Meilisearch observations for PILON's legacy benchmark model.

No ontology, product assignments, storefront filters, or schema completeness are
inferred. ``transport(request, timeout) -> (status, bytes)`` may be injected by a
trusted caller; the default transport disables proxies and redirects. Field
selectors use dotted object paths (not array traversal). JSON pointers in the
snapshot preserve literal field names and array ownership without flattening.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from hashlib import sha256
import ipaddress
import json
import math
import os
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


MAX_DOCUMENTS = 10_000
MAX_CALLS = 1_005
MAX_RESPONSE_BYTES = 8_000_000
MAX_TOTAL_BYTES = 64_000_000
MAX_FIELDS = 2_000
MAX_NODES = 1_000_000
MAX_DEPTH = 32
_MISSING = object()
_CONFIG_KEYS = {'kind', 'url', 'index', 'category', 'api_key_env', 'max_documents',
                'page_size', 'timeout_seconds', 'fields', 'text_fields', 'category_field'}
_PUBLIC_SETTINGS = ('filterableAttributes', 'searchableAttributes', 'displayedAttributes',
                    'sortableAttributes', 'distinctAttribute', 'faceting', 'pagination')


class MeilisearchError(ValueError):
    """Safe display message: excludes credentials, URLs, and response bodies."""


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def _hash(value):
    return sha256(_json(value).encode('utf-8')).hexdigest()


def _string(value, maximum=256):
    return (type(value) is str and 0 < len(value) <= maximum and bool(value.strip())
            and all(ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF for c in value))


def _selector(value):
    return (_string(value) and all(part and part == part.strip()
                                  for part in value.split('.'))
            and not any(c in value for c in '*,'))


def validate_config(config):
    """Validate and copy configuration offline, without reading environment keys.

    URL must be an origin, HTTPS except localhost/literal loopback addresses.
    ``fields=None`` observes all returned metadata; ``[]`` selects none. Text
    and category selectors are independent. Selection is local, after fetching
    whole documents, to preserve nested structures and detect omitted fields.
    """
    if type(config) is not dict or set(config) - _CONFIG_KEYS:
        raise MeilisearchError('Invalid Meilisearch configuration keys.')
    if config.get('kind') != 'meilisearch':
        raise MeilisearchError('Meilisearch configuration requires kind=meilisearch.')
    url = config.get('url')
    if not _string(url, 2048) or any(c.isspace() for c in url) or '\\' in url:
        raise MeilisearchError('Meilisearch URL must be a credential-free HTTP(S) origin.')
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
        loopback = host == 'localhost'
        if host:
            try:
                loopback = loopback or ipaddress.ip_address(host).is_loopback
            except ValueError:
                pass
        if (parts.scheme not in ('https', 'http') or not host or parts.username is not None
                or parts.password is not None or parts.path not in ('', '/')
                or '?' in url or '#' in url or '%' in parts.netloc
                or (parts.scheme == 'http' and not loopback)
                or (port is not None and not 1 <= port <= 65535)):
            raise ValueError
        host.encode('ascii')
        if not re.fullmatch(r'[A-Za-z0-9.:-]+', host):
            raise ValueError
    except (ValueError, UnicodeError):
        raise MeilisearchError('Meilisearch URL requires HTTPS except on loopback; no URL credentials, path, query, or fragment.') from None
    index = config.get('index')
    if not _string(index) or not re.fullmatch(r'[A-Za-z0-9_-]+', index):
        raise MeilisearchError('Meilisearch index must be a valid index UID.')
    if not _string(config.get('category')):
        raise MeilisearchError('Meilisearch category must be nonempty text.')
    result = dict(kind='meilisearch', url=urlunsplit((parts.scheme, parts.netloc.lower(), '', '', '')),
                  index=index, category=config['category'], api_key_env=config.get('api_key_env'),
                  max_documents=config.get('max_documents', 1000),
                  page_size=config.get('page_size', 100),
                  timeout_seconds=config.get('timeout_seconds', 10),
                  fields=config.get('fields'), text_fields=config.get('text_fields', ['description']),
                  category_field=config.get('category_field'))
    for key, maximum in (('max_documents', MAX_DOCUMENTS), ('page_size', 1000)):
        if type(result[key]) is not int or not 1 <= result[key] <= maximum:
            raise MeilisearchError('Meilisearch document/page limits are outside supported bounds.')
    if math.ceil(result['max_documents'] / result['page_size']) + 5 > MAX_CALLS:
        raise MeilisearchError('Meilisearch page size would exceed the request budget.')
    timeout = result['timeout_seconds']
    if type(timeout) not in (int, float) or not 0 < timeout <= 60 or not math.isfinite(timeout):
        raise MeilisearchError('Meilisearch timeout must be greater than zero and at most 60 seconds.')
    env = result['api_key_env']
    if env is not None and (not _string(env) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', env)):
        raise MeilisearchError('Meilisearch API key must be referenced by an environment variable name.')
    for key in ('fields', 'text_fields'):
        values = result[key]
        if values is None and key == 'fields':
            continue
        if (type(values) is not list or len(values) > 128
                or any(not _selector(v) for v in values) or len(set(values)) != len(values)):
            raise MeilisearchError('Meilisearch field selectors must be a list of unique dotted object paths.')
        result[key] = list(values)
    if result['category_field'] is not None and not _selector(result['category_field']):
        raise MeilisearchError('Meilisearch category field must be a dotted object path.')
    return result


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise MeilisearchError('Meilisearch redirect refused; no snapshot returned.')


def _transport(request, timeout):
    # ProxyHandler({}) also disables environment and Windows registry proxies.
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        status = error.code
        error.close()
        return status, b''


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _check_json(value):
    stack, nodes = [(value, 0)], 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise MeilisearchError('Meilisearch JSON structure exceeded safety bounds.')
        if isinstance(item, dict):
            stack.extend((v, depth + 1) for v in item.values())
            stack.extend((k, depth + 1) for k in item)
        elif isinstance(item, list):
            stack.extend((v, depth + 1) for v in item)
        elif isinstance(item, str):
            item.encode('utf-8')
        elif isinstance(item, float) and not math.isfinite(item):
            raise ValueError
    return nodes


class _Reader:
    def __init__(self, config, transport):
        self.config, self.transport = config, transport
        self.calls = self.bytes = self.nodes = 0
        self.headers = {'Accept': 'application/json', 'User-Agent': 'PILON-Meilisearch/1'}
        env = config['api_key_env']
        if env is not None:
            token = os.environ.get(env)
            if (not token or len(token) > 8192
                    or any(not 33 <= ord(c) <= 126 for c in token)):
                raise MeilisearchError('Meilisearch API key environment variable is missing or invalid.')
            self.headers['Authorization'] = 'Bearer ' + token

    def get(self, suffix='', **query):
        if self.calls >= MAX_CALLS:
            raise MeilisearchError('Meilisearch request budget exceeded; no snapshot returned.')
        url = self.config['url'] + '/indexes/' + self.config['index'] + suffix
        if query:
            url += '?' + urlencode(query)
        request = Request(url, headers=self.headers, method='GET')
        self.calls += 1
        try:
            status, body = self.transport(request, self.config['timeout_seconds'])
        except Exception:
            raise MeilisearchError('Meilisearch request failed; check connectivity and access.') from None
        if type(status) is not int or not 100 <= status <= 599:
            raise MeilisearchError('Meilisearch transport returned an invalid status.')
        if status != 200:
            raise MeilisearchError(f'Meilisearch HTTP {status}; no snapshot returned.')
        if type(body) is not bytes:
            raise MeilisearchError('Meilisearch transport must return response bytes.')
        self.bytes += len(body)
        if len(body) > MAX_RESPONSE_BYTES or self.bytes > MAX_TOTAL_BYTES:
            raise MeilisearchError('Meilisearch response size budget exceeded; no snapshot returned.')
        try:
            value = json.loads(body.decode('utf-8'), object_pairs_hook=_pairs)
            self.nodes += _check_json(value)
            if self.nodes > MAX_NODES:
                raise MeilisearchError('Meilisearch JSON structure exceeded safety bounds.')
            if type(value) is not dict:
                raise ValueError
        except (ValueError, UnicodeError, RecursionError):
            raise MeilisearchError('Meilisearch returned invalid or excessive JSON; no snapshot returned.') from None
        return value


def _metadata(value, index):
    if (value.get('uid') != index or 'primaryKey' not in value
            or not _string(value.get('createdAt')) or not _string(value.get('updatedAt'))
            or (value['primaryKey'] is not None and not _string(value['primaryKey']))):
        raise MeilisearchError('Meilisearch returned invalid index metadata.')
    return value


def _page(reader, offset, limit, total=None):
    page = reader.get('/documents', offset=offset, limit=limit)
    if (any(type(page.get(key)) is not int or page[key] < 0 for key in ('offset', 'limit', 'total'))
            or page['offset'] != offset or page['limit'] != limit
            or type(page.get('results')) is not list
            or any(type(d) is not dict for d in page['results'])):
        raise MeilisearchError('Meilisearch returned an invalid document page.')
    if total is not None and total != page['total']:
        raise MeilisearchError('Meilisearch source changed during the scan; retry with a stable index.')
    if len(page['results']) != min(limit, max(0, page['total'] - offset)):
        raise MeilisearchError('Meilisearch returned an incomplete or oversized document page.')
    return page['results'], page['total']


def _pointer(path):
    return '/' + '/'.join(part.replace('~', '~0').replace('/', '~1') for part in path)


def _paths(value, path=()):
    # Arrays are leaves: never merge unrelated variant/object members.
    if isinstance(value, dict) and value:
        for key, child in value.items():
            yield from _paths(child, (*path, key))
    elif path:
        yield path


def _get(document, path):
    value = document
    for part in path:
        if not isinstance(value, dict) or part not in value:
            return _MISSING
        value = value[part]
    return value


def _kind(value):
    return {str: 'string', int: 'integer', float: 'number', bool: 'boolean',
            list: 'array', dict: 'object', type(None): 'null'}[type(value)]


def _scalars(value):
    if value is _MISSING or value is None or isinstance(value, dict):
        return []
    if isinstance(value, list):
        if any(isinstance(v, (dict, list)) for v in value):
            return []
        return [v for v in value if v is not None]
    return [value]


def _scope(document, config):
    selector = config['category_field']
    if selector is None:
        return config['category'], 'configured_index_scope'
    value = _get(document, tuple(selector.split('.')))
    if value is _MISSING:
        return None, 'missing'
    if value is None:
        return None, 'null'
    if _string(value):
        return value, 'observed_single_category'
    return None, 'ambiguous_or_nonstring'


def _project(config, documents, primary_key):
    selectors = None if config['fields'] is None else [tuple(v.split('.')) for v in config['fields']]
    observed = set()
    for document in documents:
        observed.update(_paths(document))
        if len(observed) > MAX_FIELDS:
            raise MeilisearchError('Meilisearch observed field count exceeded safety bounds.')
    # Explicit parent selectors select all observed descendants, without array flattening.
    selected = observed if selectors is None else {
        p for p in observed if any(p[:len(s)] == s for s in selectors)}
    if selectors is not None:
        selected |= {s for s in selectors if not any(p[:len(s)] == s for p in selected)}
    fields, facets, categories = {}, [], set()
    scopes = [_scope(document, config) for document in documents]
    categories.update(scope for scope, _ in scopes if scope is not None)
    for path in sorted(selected):
        values, value_scopes, scope_values = {}, {}, {}
        types, counts = Counter(), Counter()
        for document, (scope, _) in zip(documents, scopes):
            raw = _get(document, path)
            if raw is _MISSING:
                counts['missing_documents'] += 1
                continue
            counts['present_documents'] += 1
            types[_kind(raw)] += 1
            if raw is None:
                counts['null_documents'] += 1
            if raw == []:
                counts['empty_array_documents'] += 1
            if isinstance(raw, list):
                counts['null_array_items'] += sum(v is None for v in raw)
                if any(isinstance(v, (dict, list)) for v in raw):
                    counts['structured_array_documents'] += 1
            for value in _scalars(raw):
                token = _json(value)
                values[token] = value
                if scope is not None:
                    scope_values.setdefault(scope, {})[token] = value
                    # The legacy model requires nonblank strings. Blank and typed
                    # values survive unchanged in statistics/document metadata.
                    if type(value) is str and value.strip():
                        value_scopes.setdefault(value, set()).add(scope)
        pointer = _pointer(path)
        fields[pointer] = dict(
            source_path=list(path), scope='sampled_documents', document_denominator=len(documents),
            **{name: counts[name] for name in ('present_documents', 'missing_documents', 'null_documents',
                                              'empty_array_documents', 'null_array_items', 'structured_array_documents')},
            types=dict(sorted(types.items())),
            observed_values=[values[k] for k in sorted(values)],
            values_by_scope={scope: [items[k] for k in sorted(items)] for scope, items in sorted(scope_values.items())},
            values_status='observed_not_exhaustive',
            structured_values='preserved_in_document_metadata_not_flattened')
        # Identifiers, exact source text, and category labels are not metadata facets.
        excluded = {(primary_key,)} if primary_key else set()
        excluded.update(tuple(s.split('.')) for s in config['text_fields'])
        if config['category_field']:
            excluded.add(tuple(config['category_field'].split('.')))
        if path not in excluded and scope_values:
            label = '.'.join(path)
            if not re.search(r'[^\W_]', label):
                label = 'Field ' + pointer
            scoped_values = {k: v for items in scope_values.values() for k, v in items.items()}
            facets.append(dict(key='meili_' + _hash(list(path)), label=label,
                               source_path=list(path), source_pointer=pointer,
                               values=sorted(value_scopes), scopes=sorted(scope_values),
                               value_scopes={v: sorted(s) for v, s in sorted(value_scopes.items())},
                               typed_observed_values=[scoped_values[k] for k in sorted(scoped_values)],
                               typed_values_by_scope=fields[pointer]['values_by_scope'],
                               observation_counts={k: fields[pointer][k] for k in (
                                   'document_denominator', 'missing_documents', 'null_documents', 'null_array_items')},
                               counts_scope='all_sampled_documents',
                               values_status='observed_strings_only_not_exhaustive',
                               typed_values_ref=pointer, schema_source='observed_source_fields',
                               scope_status='observed_category_values' if config['category_field'] else 'configured_index_scope'))
    records, sidecar, seen_ids = [], [], set()
    text_counts = {s: Counter() for s in config['text_fields']}
    for document, (scope, scope_status) in zip(documents, scopes):
        identity = document.get(primary_key, _MISSING)
        if not ((type(identity) is int and identity >= 0)
                or (type(identity) is str and re.fullmatch(r'[A-Za-z0-9_-]+', identity))):
            raise MeilisearchError('Meilisearch document has a missing or invalid primary key.')
        # Meilisearch identifies numeric 1 and string "1" as the same document.
        if str(identity) in seen_ids:
            raise MeilisearchError('Meilisearch returned duplicate document IDs; no snapshot returned.')
        seen_ids.add(str(identity))
        product_id = 'meili_' + _hash([config['url'], config['index'], str(identity)])
        item = dict(product_id=product_id, source_document_id=identity, category_scope=scope,
                    category_scope_status=scope_status, metadata={})
        for path in sorted(selected):
            value = _get(document, path)
            if value is not _MISSING:
                item['metadata'][_pointer(path)] = value
        sidecar.append(item)
        for selector in config['text_fields']:
            path = tuple(selector.split('.'))
            value = _get(document, path)
            count = text_counts[selector]
            if value is _MISSING:
                count['missing_documents'] += 1
            elif value is None:
                count['null_documents'] += 1
            elif type(value) is not str:
                count['nonstring_documents'] += 1
            else:
                count['records'] += 1
                records.append(dict(id=product_id + '_' + _hash(list(path)), role='catalog',
                                    source='meilisearch', source_system='meilisearch',
                                    category=config['category'], product_id=product_id, text=value,
                                    source_document_id=identity, source_field=selector,
                                    source_pointer=_pointer(path), category_scope=scope,
                                    category_scope_status=scope_status,
                                    ownership='source_document_no_variant_inference', synthetic=False))
    return dict(facets=facets, categories=sorted(categories), fields=fields,
                records=records, documents=sidecar,
                observed_fields=sorted(_pointer(p) for p in observed),
                omitted_fields=sorted(_pointer(p) for p in observed - selected),
                category_counts=dict(Counter(status for _, status in scopes)),
                text_coverage={s: {k: counts[k] for k in ('records', 'missing_documents', 'null_documents', 'nonstring_documents')}
                               for s, counts in text_counts.items()})


def read_meilisearch(config, *, transport=None):
    """Read a bounded, non-atomic snapshot; never mutate the index or local files.

    Raises MeilisearchError (ValueError) for invalid config, source errors,
    duplicate/missing IDs, incomplete pages, or detected source changes. The
    manifest's fingerprint describes observations, not an exhaustive schema.
    """
    config = validate_config(config)
    reader = _Reader(config, _transport if transport is None else transport)
    metadata = _metadata(reader.get(), config['index'])
    settings = reader.get('/settings')
    documents, total = [], None
    while total is None or len(documents) < min(total, config['max_documents']):
        limit = min(config['page_size'], config['max_documents'] - len(documents))
        page, total = _page(reader, len(documents), limit, total)
        documents.extend(page)
    # limit=0 reads the count without fetching documents outside the scan budget.
    _page(reader, 0, 0, total)
    final_settings = reader.get('/settings')
    final_metadata = _metadata(reader.get(), config['index'])
    if _hash(metadata) != _hash(final_metadata) or _hash(settings) != _hash(final_settings):
        raise MeilisearchError('Meilisearch source changed during the scan; retry with a stable index.')
    projection = _project(config, documents, metadata['primaryKey'])
    model = dict(category=config['category'], facets=projection['facets'], categories=projection['categories'],
                 assessment_scope='schema_only', observation_period='unknown', demand_unit='sampled_queries',
                 source_system='meilisearch', synthetic=False, assignments=[],
                 schema_status='observed_fields_not_canonical_ontology', taxonomy_complete=False)
    # Benchmark inference receives only the model, so retain the limits here too.
    # Do not copy document metadata or catalog text into its prompt context.
    model['source_scope'] = dict(
        total_documents=total, scanned_documents=len(documents), sampled=len(documents) < total,
        documents_complete=len(documents) == total, schema_complete=False,
        selected_fields=config['fields'],
        field_selection='all_returned_metadata' if config['fields'] is None else 'explicit_local_projection',
        unseen_fields='unknown_even_when_all_documents_scanned',
        category_field=config['category_field'],
        category_scope='configured_index_label' if config['category_field'] is None else 'observed_single_category_values',
        ambiguous_categories='metadata_only_excluded_from_facets',
        value_domains='observed_not_exhaustive_legacy_values_nonblank_strings_only',
        typed_value_matching='typed_values_are_not_string_matched_value_candidates',
        nested_arrays='metadata_only_no_variant_or_cross_member_assignment',
        filter_visibility='unknown', storefront_filters='unknown',
        search_filterability='separate_settings_not_product_facts_or_storefront_proof',
        consistency='no_change_detected_non_atomic')
    # Settings can contain embedder credentials/URLs. Export only a narrow, useful
    # allowlist; hash all settings for change detection without publishing them.
    public_settings = {k: deepcopy(settings[k]) for k in _PUBLIC_SETTINGS if k in settings}
    manifest = dict(
        source_system='meilisearch', synthetic=False, category=config['category'],
        coverage=dict(total_documents=total, scanned_documents=len(documents),
                      sampled=len(documents) < total, documents_complete=len(documents) == total,
                      schema_complete=False, taxonomy_complete=False,
                      selection='bounded_offset_prefix_not_random',
                      fields_complete=False, field_selection='all_returned_metadata' if config['fields'] is None else 'explicit_local_projection',
                      selected_fields=config['fields'], observed_fields=projection['observed_fields'],
                      omitted_observed_fields=projection['omitted_fields'],
                      unseen_fields='unknown_even_when_all_documents_scanned',
                      vectors='not_requested', missing_semantics='not_present_at_path_in_returned_document_including_missing_or_nonobject_ancestors',
                      field_statistics=projection['fields'], text_fields=projection['text_coverage'],
                      category_field=config['category_field'], category_scope_counts=projection['category_counts'],
                      unscoped_values='retained_in_metadata_excluded_from_model_facets'),
        provenance=dict(index={k: metadata[k] for k in ('uid', 'primaryKey', 'createdAt', 'updatedAt')},
                        source_identity_sha256=_hash([config['url'], config['index']]),
                        request_method='GET', endpoints=['index_metadata', 'settings', 'documents'],
                        record_text='unchanged_individual_string_fields_no_synthesis',
                        metadata='typed_source_values_not_text_evidence',
                        nested_arrays='preserved_no_variant_or_cross_member_assignment'),
        settings=public_settings, settings_scope='search_engine_configuration_not_product_facts',
        settings_export='allowlisted_fields_only_no_embedder_credentials', storefront_filters='unknown',
        consistency=dict(status='no_change_detected', atomic_snapshot=False,
                         checks=['index_metadata_before_after', 'settings_before_after', 'count_every_page_and_after'],
                         limitation='No transaction or revision pin; concurrent changes can evade boundary checks.'),
        documents=projection['documents'],
        request_count=reader.calls, response_bytes=reader.bytes,
        bounds=dict(max_documents=config['max_documents'], page_size=config['page_size'],
                    timeout_seconds=config['timeout_seconds'], max_calls=MAX_CALLS,
                    max_response_bytes=MAX_RESPONSE_BYTES, max_total_bytes=MAX_TOTAL_BYTES),
    )
    safe_config = {k: v for k, v in config.items() if k != 'api_key_env'}
    manifest['fingerprint'] = _hash(dict(config=safe_config, metadata=metadata,
                                         settings=settings, documents=documents))
    manifest['fingerprint_algorithm'] = 'sha256_canonical_json_utf8'
    return dict(schema_version=1, model=model, records=projection['records'], manifest=manifest)
