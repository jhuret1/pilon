"""Read an existing index; save the snapshot to a new local file."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from pilon.adapters.meilisearch import read_meilisearch


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path, help='Source-only JSON configuration')
    parser.add_argument('--output', type=Path, required=True, help='New snapshot file; never overwritten')
    args = parser.parse_args(argv)
    try:
        args.output.lstat()
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        parser.exit(1, 'Could not prepare output; check the path and directory permissions.\n')
    else:
        parser.error('Output already exists; choose a new snapshot file.')
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Stage on the destination filesystem, checking write access before any source read.
        with tempfile.TemporaryDirectory(prefix='.pilon-snapshot-', dir=args.output.parent) as directory:
            temporary = Path(directory) / args.output.name
            with temporary.open('x', encoding='utf-8', newline='\n') as stream:
                try:
                    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
                    snapshot = read_meilisearch(config)
                    payload = json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
                except (ValueError, OSError):
                    parser.exit(1, 'Could not read the source snapshot; check configuration, access, and source stability.\n')
                stream.write(payload)
            # Publish only the closed, complete file; an intervening destination wins.
            try:
                os.link(temporary, args.output)
            except FileExistsError:
                parser.error('Output already exists; choose a new snapshot file.')
    except (OSError, ValueError):
        parser.exit(1, 'Could not write output; check the path, directory permissions, free space, and hard-link support.\n')
    coverage = snapshot['manifest']['coverage']
    print(f"Read {coverage['scanned_documents']} of {coverage['total_documents']} documents; "
          f"{len(snapshot['records'])} exact text records. Schema completeness is unknown.")


if __name__ == '__main__':
    main()
