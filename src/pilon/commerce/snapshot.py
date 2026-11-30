"""Materialize provider inputs as immutable local snapshots before moving a pointer."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from ..facets.io import write_text
from ..loop.store import canonical, fingerprint
from .config import validate_config


def prepare(config, shopify_snapshot, gorgias_snapshot):
    from .shopify import build_catalog
    from .gorgias import build_demands
    config = validate_config(config)
    expected = ((shopify_snapshot, 'shop', config['shopify']['shop']),
                (shopify_snapshot, 'query', config['shopify']['query']),
                (shopify_snapshot, 'api_version', config['shopify']['api_version']),
                (gorgias_snapshot, 'tenant', config['gorgias']['domain']),
                (gorgias_snapshot, 'view_id', config['gorgias']['view_id']))
    if any(not isinstance(snapshot, dict) or snapshot.get(field) != value
           for snapshot, field, value in expected):
        raise ValueError('Source snapshot provenance does not match the configured tenant, query, API version or view.')
    scope = {key: config[key] for key in ('category', 'window_start', 'window_end')}
    model, assets, catalog_manifest = build_catalog(shopify_snapshot, **scope)
    demands, demand_manifest = build_demands(gorgias_snapshot, **scope)
    # Fetch time records an observation, not a new content revision. Keep it in
    # the sync receipt so identical source content can reuse its frozen snapshot.
    for field in ('fetched_at', 'request_count'):
        catalog_manifest.pop(field, None)
    for field in ('fetch_counts', 'duplicate_tickets', 'duplicate_messages'):
        demand_manifest.pop(field, None)
    for records, role in ((demands, 'demand'), (assets, 'catalog')):
        ids = set()
        for row in records:
            if (not isinstance(row.get('id'), str) or row['id'] in ids
                    or not isinstance(row.get('text'), str) or not row['text'].strip()
                    or row.get('category') != config['category'] or row.get('role') != role):
                raise ValueError('Connector emitted invalid or duplicate source records.')
            ids.add(row['id'])
            if role == 'demand' and row.get('count') != 1:
                raise ValueError('Each conversation must count exactly once.')
    model = deepcopy(model)
    model.update(assessment_scope='schema_only', demand_unit='distinct_conversations',
                 observation_period='declared_utc_window', **scope)
    source = dict(kind='shopify_gorgias', category=config['category'],
                  shop=config['shopify']['shop'], domain=config['gorgias']['domain'],
                  catalog_query=config['shopify']['query'], conversation_view_id=config['gorgias']['view_id'],
                  complete=catalog_manifest.get('complete') is True and demand_manifest.get('complete') is True,
                  catalog_complete=catalog_manifest.get('complete') is True,
                  conversations_complete=demand_manifest.get('complete') is True,
                  scope_basis='Operator-selected Shopify query and Gorgias view; category alignment is not inferred.',
                  filter_configuration='unknown', storefront_writes=0)
    model['source_connector'] = source
    manifest = dict(format='pilon_commerce_snapshot_v1', source=source, config=config,
                    catalog=catalog_manifest, conversations=demand_manifest,
                    counts=dict(conversations=len(demands), catalog_records=len(assets),
                                catalog_entities=len({r['product_id'] for r in assets}),
                                attributes=len(model.get('facets', [])),
                                observed_values=sum(len(f.get('values', [])) for f in model.get('facets', []))),
                    inference_calls=0, store_writes=0,
                    redaction='Known contact identifiers and common patterns; review redacted text before sharing externally.',
                    window_timezone='UTC', completeness_scope='Selected source query/view, not the whole store.')
    return model, demands, assets, manifest


def save_snapshot(output_dir, model, demands, assets, manifest):
    """Commit the entire validated directory, then atomically replace latest.json.

    Re-running identical normalized inputs reuses a snapshot. A failed fetch never
    reaches this function. A previous valid pointer survives any staging failure.
    """
    manifest = deepcopy(manifest)
    manifest['hashes'] = {key: fingerprint(value) for key, value in (
        ('model', model), ('demands', demands), ('catalog', assets))}
    identity = fingerprint([model, demands, assets, manifest])
    manifest['snapshot_id'] = identity
    content = {'model.json': canonical(model) + '\n',
               'demands.jsonl': ''.join(canonical(row) + '\n' for row in demands),
               'catalog.jsonl': ''.join(canonical(row) + '\n' for row in assets),
               'manifest.json': canonical(manifest) + '\n'}
    root = Path(output_dir)
    snapshots = root / 'snapshots'
    snapshots.mkdir(parents=True, exist_ok=True)
    target = snapshots / identity
    if target.exists():
        for name, text in content.items():
            if not (target / name).is_file() or (target / name).read_bytes() != text.encode():
                raise ValueError('Existing commerce snapshot is corrupt; latest pointer was not changed.')
    else:
        with TemporaryDirectory(dir=snapshots, prefix='.staging-') as temp:
            staging = Path(temp) / identity
            staging.mkdir()
            for name, text in content.items():
                (staging / name).write_bytes(text.encode('utf-8'))
            # Check round-trip bytes before publishing the directory.
            if any((staging / name).read_bytes() != text.encode() for name, text in content.items()):
                raise ValueError('Commerce snapshot failed its write verification.')
            try:
                os.rename(staging, target)
            except OSError:
                if not target.is_dir() or any((target / name).read_bytes() != text.encode() for name, text in content.items()):
                    raise
    pointer = dict(snapshot_id=identity, directory='snapshots/' + identity,
                   manifest_sha256=sha256(content['manifest.json'].encode()).hexdigest())
    write_text(root / 'latest.json', canonical(pointer) + '\n')
    return dict(snapshot_id=identity, path=str(target.resolve()), manifest=manifest,
                files={name.split('.')[0]: str((target / name).resolve()) for name in content})


def fetch_and_save(config, output_dir, *, environ=None, request=None):
    from .shopify import fetch_shopify
    from .gorgias import fetch_gorgias
    config = validate_config(config)
    env = os.environ if environ is None else environ
    shop, chat = config['shopify'], config['gorgias']
    def secret(name):
        value = env.get(name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Missing credential environment variable: ' + name)
        return value
    # Resolve all credentials before the first network call.
    token, email, key = secret(shop['token_env']), secret(chat['email_env']), secret(chat['api_key_env'])
    catalog = fetch_shopify(shop=shop['shop'], token=token, api_version=shop['api_version'],
                            query=shop['query'], max_products=shop['max_products'], request=request)
    conversations = fetch_gorgias(domain=chat['domain'], email=email, api_key=key,
                                 view_id=chat['view_id'], max_tickets=chat['max_tickets'], request=request)
    result = save_snapshot(output_dir, *prepare(config, catalog, conversations))
    from datetime import datetime, timezone
    write_text(Path(output_dir) / 'last-fetch.json', canonical(dict(
        snapshot_id=result['snapshot_id'], observed_at=datetime.now(timezone.utc).isoformat(),
        shopify_fetched_at=catalog.get('fetched_at'), shopify_request_count=catalog.get('request_count'),
        gorgias_fetch_counts={k: conversations.get(k) for k in ('ticket_pages', 'message_pages',
            'tickets_fetched', 'messages_fetched', 'duplicate_tickets', 'duplicate_messages')})) + '\n')
    return result
