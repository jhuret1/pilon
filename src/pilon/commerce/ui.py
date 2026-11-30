"""Local source-connector setup and a transparent commerce walkthrough."""
from html import escape
import json

from ..loop.onboarding import _CSS


def _e(value):
    return escape(str(value), quote=True)


def _latest(queue):
    for job in queue.jobs():
        item = queue.get(job['id'])
        if (item['payload'].get('model', {}).get('source_connector', {}).get('kind') == 'shopify_gorgias'
                and not item['payload'].get('options', {}).get('prepared_benchmark', {}).get('parent_job')):
            return item
    return None


_STYLE = """
.commerce-main{max-width:1280px;margin:auto;padding:52px 32px 72px}
.commerce-hero{display:grid;grid-template-columns:1.2fr 1fr;gap:64px;align-items:center;margin-bottom:42px}
.commerce-hero h1{font-size:clamp(38px,4.8vw,64px);letter-spacing:-.045em;line-height:1.04;margin:16px 0 24px}
.commerce-hero h1 em{font-style:normal;background:#d6f56a;padding:0 6px}
.commerce-hero p{font-size:18px;line-height:1.6;max-width:560px}.commerce-hero .eyebrow{font-size:11px}
.source-flow{background:#18201b;color:#fff;border-radius:16px;padding:28px}
.source-flow h2{font-size:14px;color:#cdd6c7;margin:0 0 22px}.source-line{display:flex;gap:16px;align-items:center;padding:16px 0;border-top:1px solid #3b433d}
.source-line:first-of-type{border:0}.source-icon{display:grid;place-items:center;width:44px;height:44px;flex:none;border-radius:12px;background:#d6f56a;color:#18201b;font-weight:800;font-size:22px}
.source-line strong{font-size:17px;display:block}.source-line small{color:#bec8be;display:block;margin-top:6px;line-height:1.5}
.flow-result{border-top:1px solid #3b433d;padding-top:20px;margin-top:14px;color:#d6f56a;line-height:1.6;font-weight:650}
.commerce-section{background:white;border:1px solid #d9ded3;border-radius:16px;padding:28px;margin:24px 0}
.section-top{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;margin-bottom:24px}.section-top h2{font-size:25px;margin:8px 0}.tag{font-size:11px;background:#edf1e7;color:#365640;padding:6px 9px;border-radius:20px;display:inline-block}
.commerce-stats{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:#d9ded3;border:1px solid #d9ded3;border-radius:10px;overflow:hidden;margin:22px 0}
.commerce-stats div{padding:22px;background:#fafbf6}.commerce-stats b{display:block;font-size:31px;letter-spacing:-.04em}.commerce-stats span{font-size:12px;color:#677065}
.change-grid{display:grid;grid-template-columns:1fr 1fr;gap:22px}.change-cell{border:1px solid #d9ded3;border-radius:12px;padding:22px;min-width:0}.change-cell.after{background:#f5f9e9;border-color:#c9d5aa}.change-cell h3{font-size:16px;margin:8px 0 18px}.change-cell p{line-height:1.6;margin:10px 0}.change-cell blockquote{margin:18px 0 0;padding-left:14px;border-left:3px solid #8eaa53;font-size:15px;line-height:1.65}
.commerce-table{width:100%;border-collapse:collapse;font-size:14px}.commerce-table th{text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:#727a6e}.commerce-table th,.commerce-table td{padding:14px 10px;border-bottom:1px solid #e5e8df;vertical-align:top}.commerce-table td:first-child{font-weight:600}.commerce-table small{color:#677065;display:block;margin-top:6px}
.source-setup{display:grid;grid-template-columns:1fr 1fr;gap:28px}.source-setup h3{font-size:18px;margin-top:0}.source-setup .field{display:block;margin:16px 0}.source-setup input{box-sizing:border-box;width:100%;padding:11px 12px;border:1px solid #cdd3c5;border-radius:7px;font:inherit;margin-top:7px}
.source-setup .field small{display:block;font-size:12px;line-height:1.5;margin-top:6px;color:#677065}.code-card{background:#f3f5ed;border:1px solid #d9ded3;border-radius:10px;padding:18px;margin:14px 0}.code-card strong{font-size:13px}.code-card pre{font-size:12px;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.6;margin:12px 0 0}.commerce-main .small{font-size:12px;line-height:1.7;color:#687062}.commerce-main .status{font-size:13px}.commerce-main button{cursor:pointer}.commerce-main details{margin-top:18px}.commerce-main summary{cursor:pointer;font-weight:600;padding:10px 0}.commerce-main .actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.commerce-main .note{font-size:13px;line-height:1.6}
@media(max-width:850px){.commerce-hero{grid-template-columns:1fr;gap:24px}.commerce-main{padding:28px 20px}.source-setup,.change-grid{grid-template-columns:1fr}.section-top{flex-wrap:wrap}.commerce-stats{grid-template-columns:repeat(2,1fr)}.commerce-section{padding:20px}.commerce-table{font-size:13px}}
@media(prefers-reduced-motion:no-preference){.commerce-section{animation:appear .35s ease-out}@keyframes appear{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:translateY(0)}}}
"""


_SCRIPT = r"""
(() => {
const $ = id => document.getElementById(id);
const fields = ['shop','domain','query','view_id','window_start','window_end','category'];
function config() {
  const values = Object.fromEntries(fields.map(id=>[id,$(id).value.trim()]));
  if(!/^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.myshopify\.com$/.test(values.shop)) throw Error('Use your-store.myshopify.com, without https://.');
  if(!/^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.gorgias\.com$/.test(values.domain)) throw Error('Use your-team.gorgias.com, without https://.');
  if(!values.category || !values.query) throw Error('Choose a category and its Shopify query.');
  if(!/^\d+$/.test(values.view_id) || Number(values.view_id)<1 || !Number.isSafeInteger(Number(values.view_id))) throw Error('Enter the Gorgias view ID for this category.');
  if(!values.window_start || !values.window_end || values.window_start>values.window_end) throw Error('Choose an ordered observation window.');
  return {version:1,category:values.category,window_start:values.window_start,window_end:values.window_end,
    shopify:{shop:values.shop,token_env:'SHOPIFY_ACCESS_TOKEN',api_version:'2026-10',query:values.query,max_products:1000},
    gorgias:{domain:values.domain,email_env:'GORGIAS_EMAIL',api_key_env:'GORGIAS_API_KEY',view_id:Number(values.view_id),max_tickets:100}};
}
function update(){try{$('source-json').textContent=JSON.stringify(config(),null,2);$('source-download').disabled=false;$('source-status').textContent='Configuration ready. No connection has been made.';}catch(e){$('source-json').textContent='Complete the source settings.';$('source-download').disabled=true;$('source-status').textContent=e.message;}}
fields.forEach(id=>$(id).addEventListener('input',update));
$('source-download').addEventListener('click',()=>{try{const data=JSON.stringify(config(),null,2)+'\n';const url=URL.createObjectURL(new Blob([data],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='commerce.config.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){$('source-status').textContent=e.message;}});
update();
})();
"""


def render_commerce(queue):
    job = _latest(queue)
    sample = ''
    if job:
        result = job.get('result') or {}
        bp = result.get('benchmark', {})
        records = job['payload'].get('records', [])
        demands = [row for row in records if row.get('role') == 'demand']
        covered = {c['record_id'] for c in bp.get('already_represented', [])}
        proposals = [c for c in bp.get('candidates', []) if c.get('gap_type') in ('schema_gap', 'value_gap', 'filter_proposal')]
        unresolved = {p['record_id'] for c in bp.get('candidates', []) if c.get('gap_type') == 'unresolved_intent' for p in c.get('demand_records', [])}
        synthetic = job['payload'].get('synthetic', False)
        banner = 'Synthetic walkthrough · supplied decisions · no API calls' if synthetic else 'Imported conversations · inspect execution details in Benchmark'
        sample = '<div class="section-top"><div><span class="section-label">Your latest commerce run</span><h2>From a question to a catalog change.</h2><span class="tag">' + _e(banner) + '</span></div><a class="cta" href="/jobs/' + _e(job['id']) + '#opportunities">Open Benchmark ↗</a></div>'
        sample += '<div class="commerce-stats">' + ''.join('<div><b>' + str(n) + '</b><span>' + label + '</span></div>' for n, label in (
            (len(demands), 'Distinct conversations'), (len(covered), 'With a covered requirement'),
            (len(proposals), 'Grouped proposals'), (len(unresolved), 'Conversations to clarify'))) + '</div>'
        sample += '<p class="small">A conversation can contain multiple requirements. These categories can overlap; their counts do not sum to a customer total.</p>'
        rows = []
        for c in proposals[:5]:
            rows.append('<tr><td>' + _e(c['label']) + '<small>' + _e(c.get('requested_value') or 'New attribute') + '</small></td><td>' + ('Extend an existing value domain' if c['gap_type'] == 'value_gap' else 'Explore a new attribute') + '</td><td>' + str(c.get('demand_events', 0)) + ' conversation(s)</td></tr>')
        if rows:
            sample += '<table class="commerce-table"><thead><tr><th>Requested property</th><th>Proposed next step</th><th>Demand</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>'
    else:
        sample = '<div class="section-top"><div><span class="section-label">Try the workflow</span><h2>One category. Real distinctions.</h2><span class="tag">Fictional bags and conversations</span></div></div><p>Run the included example to see covered needs, value extensions, new attributes and unanswered questions in Benchmark.</p>'
    sample += '<div class="code-card"><strong>Run the offline commerce walkthrough</strong><pre>pilon connect demo --db runtime/background.sqlite\npilon start --db runtime/background.sqlite</pre></div>'
    fields = ''.join('<label class="field" for="' + key + '">' + label + '<input id="' + key + '" type="' + kind + '" value="' + _e(value) + '" autocomplete="off"><small>' + help_text + '</small></label>' for key, label, kind, value, help_text in (
        ('category', 'Category to analyze', 'text', 'Bags', 'Use one declared category for both source selections.'),
        ('shop', 'Shopify tenant', 'text', 'your-store.myshopify.com', 'Read-only catalogue access; no token in this form.'),
        ('query', 'Shopify product query', 'text', 'product_type:Bags', 'The query must select the category above.'),
        ('domain', 'Gorgias tenant', 'text', 'your-team.gorgias.com', 'Read ticket and message access.'),
        ('view_id', 'Gorgias view ID', 'number', '123', 'Select a view containing the conversations for this category.'),
        ('window_start', 'From · UTC', 'date', '2026-11-01', 'Customer message dates, inclusive.'),
        ('window_end', 'Through · UTC', 'date', '2026-11-30', 'Messages outside this window do not count as demand.')))
    body = '''<a class="skip" href="#main">Skip to commerce setup</a><header class="topbar"><a class="brand" href="/start"><span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>PILON</a><nav aria-label="Main navigation"><a href="/start">Get started</a><a href="/commerce" aria-current="page">Commerce sources</a><a href="/connectors#connectors">Models</a><a href="/">Workspace ↗</a></nav><small>LOCAL / ALPHA</small></header>
<main id="main" class="commerce-main"><section class="commerce-hero"><div><p class="eyebrow">Shopify + Gorgias / read-only sources</p><h1>They ask.<br>Your catalog<br><em>gets smarter.</em></h1><p>Find the product knowledge your customers keep asking for. Reuse what exists. Propose what is missing. Keep the evidence.</p><div class="hero-actions"><a class="cta" href="#walkthrough">See the walkthrough ↗</a><a class="text-link" href="#source-setup">Connect your sources →</a></div></div><aside class="source-flow"><h2>TWO INPUTS. ONE REVIEWABLE CHANGE.</h2><div class="source-line"><span class="source-icon" aria-hidden="true">G</span><div><strong>What customers ask</strong><small>Gorgias conversations · customer messages + context</small></div></div><div class="source-line"><span class="source-icon" aria-hidden="true">S</span><div><strong>What the catalog already knows</strong><small>Shopify fields, values, products and variants</small></div></div><div class="flow-result">Already covered → keep it<br>Missing knowledge → investigate it<br>Supported change → preview it</div></aside></section>
<section class="commerce-section" id="walkthrough">''' + sample + '''</section>
<section class="commerce-section"><div class="section-top"><div><span class="section-label">Worked example / illustrative</span><h2>“Will my 16-inch laptop fit?”</h2></div><span class="tag">A question is not product evidence</span></div><div class="change-grid"><div class="change-cell"><span class="section-label">Before / catalog model</span><h3>Laptop compatibility</h3><p>Observed values: <strong>13-inch · 15-inch</strong></p><p>A 16-inch request is a value to investigate. The existing field should be reused.</p></div><div class="change-cell after"><span class="section-label">After / proposed value</span><h3>+ 16-inch</h3><p>Assign only to products supported by their source.</p><blockquote>“The padded laptop compartment fits laptops up to 16 inches.”</blockquote><p class="small">Fictional product source. A bag’s 16-inch exterior dimension alone would not qualify.</p></div></div></section>
<section class="commerce-section" id="source-setup"><div class="section-top"><div><span class="section-label">Bring your store</span><h2>Configure locally. Import explicitly.</h2><p class="small">This form prepares a file. It does not connect accounts, call a model or write to your store.</p></div><span class="tag">Adapters available · account not connected</span></div><div class="source-setup"><div>''' + fields + '''<button type="button" class="cta" id="source-download" disabled>Download commerce.config.json</button><p id="source-status" class="status" role="status" aria-live="polite"></p><details><summary>Preview source configuration</summary><pre id="source-json"></pre></details></div><div><h3>Three steps to your benchmark.</h3><div class="code-card"><strong>1 / Check the source settings</strong><pre>pilon connect shopify-gorgias --config commerce.config.json</pre></div><p class="small">Dry run. No credentials are read. No network request.</p><div class="code-card"><strong>2 / Import authorized source accounts</strong><pre>pilon connect shopify-gorgias --config commerce.config.json --fetch</pre></div><p class="small">Set SHOPIFY_ACCESS_TOKEN, GORGIAS_EMAIL and GORGIAS_API_KEY in your terminal environment. Use a Shopify token with read_products access and Gorgias read access. Never put secrets in the JSON.</p><div class="code-card"><strong>3 / Review requests with your chosen model</strong><pre>pilon benchmark run --model MODEL_PATH --signals DEMANDS_PATH --config pilon.config.json --output-dir runtime/commerce-benchmark --db runtime/background.sqlite</pre></div><p class="small">Use the paths printed by the import. Configure an inference provider on the Models page. Inspect this dry run, then add --execute to call that provider. Raise max_records explicitly if importing more than 20 conversations.</p><a class="text-link" href="/connectors#connectors">Choose a model →</a><details><summary>What is preserved</summary><p class="small">An immutable snapshot stores the model, customer messages, separate conversation context, product sources and completeness report. Repeated imports reuse identical snapshots. Truncated source selections are labelled incomplete. Empty fields stay in the model. Private notes are excluded; automated redaction is best-effort.</p></details><details><summary>What happens after Benchmark</summary><p class="small">Select a proposal for Extract and use the exported catalog.jsonl as its source. Preview supported changes in Induct. Shopify publication and Search &amp; Discovery filter activation remain separate integrations; this connector never writes to your store.</p></details></div></div><noscript><p>Use configs/shopify-gorgias.example.json from the repository. The command instructions remain usable without JavaScript.</p></noscript></section></main>'''
    return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Commerce sources · PILON</title><style>' + _CSS + _STYLE + '</style></head><body>' + body + '<script>' + _SCRIPT + '</script></body></html>'
