"""Portable, escaped reports built from validated semantic review checkpoints."""
import csv
from collections import Counter
from html import escape
import io
import json
from pathlib import Path

from ..facets.io import write_text
from ..loop.store import fingerprint


LABELS = {
    'represented': 'Covered',
    'value_gap': 'Value not observed',
    'attribute_gap': 'Attribute not observed',
    'filter_proposal': 'Grouping to explore',
    'unresolved': 'Needs clarification',
}


def _csv_cell(value):
    value = '' if value is None else str(value)
    # Spreadsheet formula injection is possible even behind leading whitespace.
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value


def export_review_report(output_dir, *, source_manifest=None):
    """Export JSON/CSV/HTML views of an existing completed run; no model calls.

    Each row is a criterion, not a product assignment or independently audited fact.
    The authoritative source remains reviews.json and its immutable input hashes.
    """
    root = Path(output_dir)
    checkpoint = json.loads((root / 'checkpoint.json').read_text(encoding='utf-8'))
    if checkpoint.get('status') != 'completed':
        raise ValueError('Only a completed, validated Benchmark can be exported')
    document = json.loads((root / 'reviews.json').read_text(encoding='utf-8'))
    from ..model_review import cumulative_report
    if (any(document.get(key) != value for key, value in checkpoint['identity'].items()) or
            document.get('inference') != cumulative_report(checkpoint['sessions'])):
        raise ValueError('Review identity or usage no longer matches the validated checkpoint')
    expected = checkpoint['reviews']
    if (len(document['reviews']) != len(expected) or
            len({r.get('record_id') for r in document['reviews']}) != len(expected) or
            any(expected.get(r.get('record_id'), {}).get('review_hash') != fingerprint(r) for r in document['reviews'])):
        raise ValueError('Review export no longer matches the validated checkpoint')
    rows = []
    for review in document['reviews']:
        for criterion in review['criteria']:
            rows.append(dict(record_id=review['record_id'], assessment=criterion['assessment'],
                             attribute=criterion.get('fact_key') or criterion.get('proposed_key') or criterion['label'],
                             value=criterion.get('value'), matched_value=criterion.get('matched_value'),
                             quote=criterion['quote'], start=criterion['start'], end=criterion['end'],
                             rationale=criterion['rationale']))
    counts = dict(Counter(row['assessment'] for row in rows))
    report = dict(schema_version=1, counts=counts, requests=len(document['reviews']),
                  criteria=len(rows), source_manifest=source_manifest, inference=document.get('inference'),
                  publication_status='not_published', rows=rows,
                  limitation='Compared with the supplied snapshot. Non-observation is not catalog-wide absence; model decisions are not an accuracy audit.')
    write_text(root / 'report.json', json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    buffer = io.StringIO(newline='')
    writer = csv.writer(buffer)
    columns = ['record_id', 'assessment', 'attribute', 'value', 'matched_value', 'quote', 'start', 'end', 'rationale']
    writer.writerow(columns)
    writer.writerows([_csv_cell(row.get(key)) for key in columns] for row in rows)
    write_text(root / 'report.csv', buffer.getvalue(), newline='')
    cards = ''.join(f'<div><strong>{counts.get(key, 0)}</strong>{label}</div>' for key, label in LABELS.items())
    body = ''.join('<tr>' + ''.join('<td>' + escape(str(value if value is not None else '—')) + '</td>'
                                  for value in [row['record_id'], LABELS.get(row['assessment'], row['assessment']),
                                                row['attribute'], row['value'], row['quote'], row['rationale']]) + '</tr>'
                   for row in rows)
    provenance = escape(json.dumps(source_manifest, ensure_ascii=False, indent=2)) if source_manifest else 'Supplied model snapshot; see reviews.json for input hashes.'
    html = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PILON · Benchmark report</title><style>
body{font:16px/1.6 system-ui,sans-serif;color:#202436;background:#f7f8fc;margin:0;padding:clamp(16px,4vw,60px)}
h1{font-size:clamp(26px,4vw,44px);margin-bottom:4px}p{max-width:85ch;color:#535d72}.cards{display:flex;gap:14px;flex-wrap:wrap;margin:32px 0}
.cards div{background:white;border:1px solid #dfe3ef;border-radius:12px;padding:18px;min-width:140px}.cards strong{display:block;font-size:30px;color:#6042c4}
.table{overflow:auto;background:white;border:1px solid #dfe3ef;border-radius:12px}table{border-collapse:collapse;width:100%;min-width:900px}
th,td{text-align:left;padding:14px;vertical-align:top;border-bottom:1px solid #e8ebf3}th{background:#eeedf8}td:nth-child(5){min-width:220px}pre{white-space:pre-wrap;overflow-wrap:anywhere}details{margin-top:24px}
</style><main><small>PILON / BENCHMARK · NOT PUBLISHED</small><h1>What your catalog can explain.</h1>
<p>Covered requests, proposed additions and questions that need clarification. Every row links the decision to the exact customer wording.</p>'''
    html += f'<section class="cards">{cards}</section><p>{escape(report["limitation"])}</p>'
    html += '<div class="table"><table><thead><tr><th>Request</th><th>Decision</th><th>Attribute</th><th>Value</th><th>Customer wording</th><th>Reason</th></tr></thead><tbody>' + body + '</tbody></table></div>'
    html += '<details><summary>Source scope and provenance</summary><pre>' + provenance + '</pre></details></main></html>'
    write_text(root / 'report.html', html)
    return {name: str((root / ('report.' + name)).resolve()) for name in ('json', 'csv', 'html')}
