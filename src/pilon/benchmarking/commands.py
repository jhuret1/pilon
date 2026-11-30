"""Read an existing search index, then benchmark requests against its snapshot."""
import csv
import json
from pathlib import Path

from ..facets.io import write_text
from ..loop.store import fingerprint
from ..providers import load_config as load_inference_config, _json_loads
from .report import export_review_report


def configure(subparsers):
    parser = subparsers.add_parser('index', help='Benchmark an existing index: offline preview, explicit fetch and inference')
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--fetch', action='store_true', help='Read the index into a frozen local snapshot (never writes to the index)')
    parser.add_argument('--execute', action='store_true', help='Allow inference against the saved snapshot')


def load_config(path):
    from ..adapters.meilisearch import validate_config
    path = Path(path).resolve()
    config = _json_loads(path.read_text(encoding='utf-8-sig'))
    expected = {'version', 'source', 'demands', 'inference_config', 'output_dir'}
    if not isinstance(config, dict) or set(config) != expected or type(config['version']) is not int or config['version'] != 1:
        raise ValueError('Index config requires version=1, source, demands, inference_config and output_dir')
    config['source'] = validate_config(config['source'])
    demands = config['demands']
    if not isinstance(demands, dict) or not {'path', 'id_column', 'text_column'} <= demands.keys() or set(demands) - {'path', 'id_column', 'text_column', 'source'}:
        raise ValueError('demands requires path, id_column, text_column and optionally source')
    for value in [config['inference_config'], config['output_dir'], *demands.values()]:
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Config paths and column names must be nonempty strings')
    for obj, key in [(config, 'inference_config'), (config, 'output_dir'), (demands, 'path')]:
        obj[key] = str((path.parent / obj[key]).resolve())
    root = Path(config['output_dir'])
    # Generated files must never replace a source/config, even on a failed run.
    if any(p == root or root in p.parents for p in (path, Path(config['inference_config']), Path(demands['path']))):
        raise ValueError('Keep input files and configs outside the output directory')
    return config


def read_demands(config):
    """Map explicit query columns, preserving original Unicode and stable IDs."""
    spec = config['demands']
    path = Path(spec['path'])
    if path.suffix.lower() == '.csv':
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
    elif path.suffix.lower() == '.jsonl':
        rows = [_json_loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    else:
        raise ValueError('Demand input must be CSV or JSONL')
    out, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Each request must be an object')
        rid, text = row.get(spec['id_column']), row.get(spec['text_column'])
        if not isinstance(rid, str) or not rid.strip() or not isinstance(text, str) or not text.strip() or rid in seen:
            raise ValueError('Requests require unique nonempty string IDs and unchanged text')
        seen.add(rid)
        out.append(dict(id=rid, text=text, category=config['source']['category'], role='demand',
                        source=spec.get('source', 'customer_queries'), count=1, count_basis='one_input_record'))
    if not out:
        raise ValueError('At least one customer request is required')
    return out


def run_index(config, *, fetch=False, execute=False, source_transport=None, client_factory=None, transport=None):
    """No remote calls on preview; source and model permissions are independent.

    Resume always uses the same content-verified snapshot. To refresh an index,
    choose another output directory rather than mutate a running comparison.
    """
    from ..adapters.meilisearch import read_meilisearch
    from ..model_review import run_benchmark
    records = read_demands(config)
    inference = load_inference_config(config['inference_config'])
    if len(records) > inference['benchmark']['max_records']:
        raise ValueError('Too many requests for benchmark.max_records; partition explicitly')
    root = Path(config['output_dir'])
    snapshot_path = root / 'source-snapshot.json'
    source_hash = fingerprint(config['source'])
    snapshot = None
    if snapshot_path.exists():
        envelope = _json_loads(snapshot_path.read_text(encoding='utf-8'))
        if (envelope.get('source_config_hash') != source_hash or
                envelope.get('content_hash') != fingerprint(envelope.get('snapshot'))):
            raise ValueError('Snapshot changed or source config differs; choose a new output directory')
        snapshot = envelope['snapshot']
    elif fetch:
        snapshot = read_meilisearch(config['source'], transport=source_transport)
        # Exclusive ownership avoids two fetchers replacing each other's snapshots.
        root.mkdir(parents=True, exist_ok=True)
        lock = root / 'source.lock'
        owns_lock = False
        try:
            with lock.open('x', encoding='utf-8'):
                owns_lock = True
                if snapshot_path.exists():
                    raise ValueError('Another process saved a source snapshot; retry using it')
                envelope = dict(schema_version=1, source_config_hash=source_hash, content_hash=fingerprint(snapshot), snapshot=snapshot)
                write_text(snapshot_path, json.dumps(envelope, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
        except FileExistsError:
            raise ValueError('Another source fetch owns this directory') from None
        finally:
            # Only the process that acquired the lock may release it.
            if owns_lock:
                lock.unlink(missing_ok=True)
    if snapshot is None:
        if execute:
            raise ValueError('No saved source snapshot; use --fetch first (or --fetch --execute)')
        return dict(status='configured', dry_run=True, requests=len(records), source=config['source']['kind'],
                    snapshot='not_fetched', next_step='Add --fetch to read the index; --execute separately enables inference',
                    publication_status='not_published')
    summary = run_benchmark(snapshot['model'], records, inference, output_dir=root / 'benchmark',
                            db=root / 'jobs.sqlite', execute=execute, client_factory=client_factory, transport=transport,
                            source_identity=dict(config_hash=source_hash, snapshot_hash=fingerprint(snapshot)))
    summary['source_manifest'] = snapshot['manifest']
    if execute:
        summary['exports'] = export_review_report(root / 'benchmark', source_manifest=snapshot['manifest'])
    return summary


def execute(args):
    result = run_index(load_config(args.config), fetch=args.fetch, execute=args.execute)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return result
