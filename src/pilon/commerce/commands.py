"""Source sync is explicit; reading credentials and model inference are separate."""
import json
from pathlib import Path


def configure(parser):
    sub = parser.add_subparsers(dest='connection_command', required=True)
    commerce = sub.add_parser('shopify-gorgias', help='Prepare a read-only commerce import; --fetch performs source API calls')
    commerce.add_argument('--config', type=Path, required=True)
    commerce.add_argument('--output-dir', type=Path, default=Path('runtime/commerce'))
    commerce.add_argument('--fetch', action='store_true', help='Read authorized Shopify/Gorgias sources; no model or storefront writes')
    demo = sub.add_parser('demo', help='Run the fictional bags + conversations example without an API key')
    demo.add_argument('--output-dir', type=Path, default=Path('runtime/commerce-demo'))
    demo.add_argument('--db', type=Path, default=Path('runtime/background.sqlite'))
    demo.add_argument('--serve', action='store_true')
    demo.add_argument('--port', type=int, default=8473)


def execute(args):
    if args.connection_command == 'demo':
        if not 0 <= args.port <= 65535:
            raise ValueError('Port must be between 0 and 65535.')
        from .demo import run_demo
        result = run_demo(args.output_dir, args.db)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.serve:
            from ..loop.app import serve
            from ..loop.store import Queue
            serve(Queue(args.db), args.port)
        return result
    from .config import load_config
    config = load_config(args.config)
    if not args.fetch:
        result = dict(dry_run=True, scope=config['category'], source_config=config,
                      max_products=config['shopify']['max_products'],
                      max_conversations=config['gorgias']['max_tickets'],
                      output_dir=str(args.output_dir), source_api_calls=0,
                      inference_calls=0, store_writes=0,
                      next_step='Add --fetch to read the configured source accounts. Model inference is a separate benchmark command.')
    else:
        from .snapshot import fetch_and_save
        if args.output_dir.resolve() == args.config.resolve():
            raise ValueError('Configuration and output directory must be distinct.')
        result = fetch_and_save(config, args.output_dir)
        result['next_step'] = ('Use files.model and files.demands with pilon benchmark run. '
                               'Product source files.catalog is reserved for Extract. '
                               'No model was called and no store data was changed.')
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return result
