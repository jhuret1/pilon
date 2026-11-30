"""Acceptance check against a real, disposable loopback Meilisearch service.

Creates a uniquely named synthetic index, runs the read-only adapter, then deletes
only that index. Never invokes a model. Start the service separately (see CI).
"""
import argparse
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler
import uuid

from pilon.adapters.meilisearch import read_meilisearch


def check(url):
    parts = urlsplit(url)
    if parts.scheme != 'http' or parts.hostname not in {'localhost', '127.0.0.1', '::1'} or parts.path not in ('', '/') or parts.query or parts.fragment or parts.username:
        raise ValueError('Acceptance fixture requires an unauthenticated loopback service')
    url = url.rstrip('/')
    http = build_opener(ProxyHandler({}))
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
        return dict(status='passed', service=request('GET', '/version'), documents=4, pagination=True,
                    exact_unicode=True, source_unchanged=True, deterministic_fingerprint=True,
                    sample_not_schema=True, model_calls=0)
    finally:
        task(request('DELETE', f'/indexes/{index}'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:17700')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    result = check(args.url)
    text = json.dumps(result, indent=2) + '\n'
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding='utf-8')
    print(text)
