"""Acceptance check against a real, disposable loopback Meilisearch service.

Creates a uniquely named synthetic index, runs the read-only adapter, then deletes
only that index. Never invokes a model. Start the service separately (see CI).
"""
import argparse
from html import escape
import json
from pathlib import Path
import time
from urllib.error import URLError, HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
import uuid

from pilon.adapters.meilisearch import read_meilisearch
from pilon.facets.io import write_text


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def export_snapshot(snapshot, root):
    """A visible result from real reads, not simulated semantic decisions."""
    root = Path(root)
    files = {
        'snapshot.json': snapshot,
        'model.json': snapshot['model'],
        'records.json': snapshot['records'],
    }
    for name, value in files.items():
        write_text(root / name, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    fields = snapshot['manifest']['coverage']['field_statistics']
    rows = ''.join('<tr>' + ''.join('<td>' + escape(str(v)) + '</td>' for v in
        [name, json.dumps(stats['observed_values'], ensure_ascii=False), stats['null_documents'], stats['missing_documents']]) + '</tr>'
        for name, stats in fields.items())
    quotes = ''.join('<li><blockquote>' + escape(r['text']) + '</blockquote></li>' for r in snapshot['records'])
    html = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PILON · Meilisearch adapter test</title><style>
body{font:16px/1.6 system-ui,sans-serif;max-width:1000px;margin:40px auto;padding:24px;color:#202436;background:#f7f8fc}
h1{font-size:36px}table{width:100%;border-collapse:collapse;background:white}td,th{text-align:left;padding:14px;border:1px solid #dfe3ef}
blockquote{background:white;border-left:3px solid #6042c4;padding:16px;white-space:pre-wrap}p{color:#535d72}li{list-style:none}ul{padding:0}.scroll{overflow:auto}
</style><main><small>PILON / MEILISEARCH · SYNTHETIC PRODUCTS</small><h1>Your index, read back exactly.</h1>
<p>Four synthetic products were imported into a temporary local index. PILON read their attributes, typed values and exact descriptions. The temporary index was removed. No model was invoked and no ontology decisions were simulated.</p>
<h2>Observed fields and values</h2><p>Null and missing are separate. Complete document coverage does not prove a complete business schema.</p>
<div class="scroll"><table><tr><th>Field</th><th>Typed values</th><th>Null</th><th>Missing</th></tr>'''
    html += rows + '</table></div><h2>Exact source descriptions</h2><ul>' + quotes + '</ul>'
    html += '<p>Inspect <a href="snapshot.json">snapshot.json</a>, <a href="model.json">model.json</a> and <a href="records.json">records.json</a> next to this report. For covered/gap decisions, run the separate LangChain example or explicitly configure real inference.</p></main></html>'
    write_text(root / 'report.html', html)
    return str((root / 'report.html').resolve())


def check(url, *, output_dir=None):
    parts = urlsplit(url)
    if parts.scheme != 'http' or parts.hostname not in {'localhost', '127.0.0.1', '::1'} or parts.path not in ('', '/') or parts.query or parts.fragment or parts.username:
        raise ValueError('Acceptance fixture requires an unauthenticated loopback service')
    url = url.rstrip('/')
    http = build_opener(ProxyHandler({}), _NoRedirect())
    def request(method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        with http.open(Request(url + path, data=data, method=method, headers={'Content-Type': 'application/json'}), timeout=10) as response:
            return json.loads(response.read())
    def task(result):
        uid = result['taskUid']
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            state = request('GET', f'/tasks/{uid}')
            if state['status'] == 'succeeded':
                return
            if state['status'] in {'failed', 'canceled'}:
                raise AssertionError('Synthetic fixture task failed')
            time.sleep(.1)
        raise TimeoutError('Synthetic fixture task timed out')
    # Docker can return before the service starts listening. Bound this wait and
    # fail with a useful message, rather than a platform-specific socket traceback.
    deadline = time.monotonic() + 15
    while True:
        try:
            if request('GET', '/health').get('status') != 'available':
                raise ValueError('The loopback service did not identify itself as available Meilisearch')
            break
        except HTTPError:
            raise ValueError('The demo needs an unauthenticated disposable Meilisearch service; see the quickstart') from None
        except (URLError, TimeoutError, ConnectionError):
            if time.monotonic() >= deadline:
                raise ValueError('Meilisearch is not reachable. Start the Docker command in docs/adapter-quickstart.md; for Docker in WSL, run the test in WSL too.') from None
            time.sleep(.2)
    index = 'pilon_acceptance_' + uuid.uuid4().hex
    task(request('POST', '/indexes', {'uid': index, 'primaryKey': 'id'}))
    try:
        documents = [
            dict(id='one', category='Tools', power='cordless', waterproof=True, voltage=18, description='Café 🔧 cordless drill.'),
            dict(id='two', category='Tools', power='corded', waterproof=False, voltage=220, description='A corded drill.'),
            dict(id='three', category='Tools', power=None, description='No power specification.'),
            dict(id='four', category='Garden', description='A hand trowel.'),
        ]
        task(request('POST', f'/indexes/{index}/documents', documents))
        task(request('PATCH', f'/indexes/{index}/settings', {'filterableAttributes': ['power', 'category']}))
        config = dict(kind='meilisearch', url=url, index=index, category='Products', category_field='category',
                      max_documents=4, page_size=2, fields=['power', 'voltage', 'waterproof'], text_fields=['description'])
        before = request('GET', f'/indexes/{index}')
        snapshot = read_meilisearch(config)
        after = request('GET', f'/indexes/{index}')
        assert before == after, 'Read-only adapter mutated index metadata'
        coverage = snapshot['manifest']['coverage']
        assert coverage['scanned_documents'] == coverage['total_documents'] == 4
        assert coverage['documents_complete'] and not coverage['schema_complete']
        assert not snapshot['manifest']['consistency']['atomic_snapshot']
        assert {r['text'] for r in snapshot['records']} == {d['description'] for d in documents}
        assert snapshot['manifest']['coverage']['field_statistics']['/power']['null_documents'] == 1
        assert snapshot['manifest']['coverage']['field_statistics']['/power']['missing_documents'] == 1
        repeated = read_meilisearch(config)
        assert snapshot['manifest']['fingerprint'] == repeated['manifest']['fingerprint']
        sampled = read_meilisearch(dict(config, max_documents=2))
        assert sampled['manifest']['coverage']['sampled']
        result = dict(status='passed', service=request('GET', '/version'), documents=4, pagination=True,
                    exact_unicode=True, source_unchanged=True, deterministic_fingerprint=True,
                    sample_not_schema=True, model_calls=0)
    finally:
        task(request('DELETE', f'/indexes/{index}'))
    # Do not advertise a successful cleanup until the deletion task completes.
    if output_dir is not None:
        result['report'] = export_snapshot(snapshot, output_dir)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:17700')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--output-dir', type=Path, help='Also export the observed model, source records and a readable HTML report')
    args = parser.parse_args()
    try:
        result = check(args.url, output_dir=args.output_dir)
    except (ValueError, OSError, AssertionError, TimeoutError):
        parser.exit(1, 'Meilisearch test did not complete. Check the local service, Docker/WSL networking and write permissions; see docs/adapter-quickstart.md.\n')
    text = json.dumps(result, indent=2) + '\n'
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding='utf-8')
    print(text)
