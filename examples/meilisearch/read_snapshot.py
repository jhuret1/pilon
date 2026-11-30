"""Read an existing index; save the snapshot to a new local file."""
import argparse
import json
from pathlib import Path

from pilon.adapters.meilisearch import read_meilisearch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path, help='Source-only JSON configuration')
    parser.add_argument('--output', type=Path, required=True, help='New snapshot file; never overwritten')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists; choose a new snapshot file.')
    try:
        config = json.loads(args.config.read_text(encoding='utf-8-sig'))
        snapshot = read_meilisearch(config)
        payload = json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    except (ValueError, OSError):
        parser.exit(1, 'Could not read the source snapshot; check configuration, access, and source stability.\n')
    with args.output.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(payload)
    coverage = snapshot['manifest']['coverage']
    print(f"Read {coverage['scanned_documents']} of {coverage['total_documents']} documents; "
          f"{len(snapshot['records'])} exact text records. Schema completeness is unknown.")


if __name__ == '__main__':
    main()
