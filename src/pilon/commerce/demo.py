"""Fictional commerce walkthrough with explicit supplied semantic decisions.

This exercises the real source transformations, Benchmark, Extract and Induct.
It does not measure model accuracy: all interpretations/annotations are fixtures.
"""
from copy import deepcopy
from pathlib import Path

from ..facets.io import write_text
from ..loop.store import Queue, canonical
from .snapshot import prepare, save_snapshot


def _connection(nodes):
    return dict(nodes=nodes, pageInfo=dict(hasNextPage=False, endCursor=None))


def source_fixtures():
    config = dict(version=1, category='Bags', window_start='2026-11-01', window_end='2026-11-30',
                  shopify=dict(shop='pilon-example.myshopify.com', token_env='SHOPIFY_ACCESS_TOKEN',
                               api_version='2026-10', query='product_type:Bags', max_products=1000),
                  gorgias=dict(domain='pilon-example.gorgias.com', email_env='GORGIAS_EMAIL',
                               api_key_env='GORGIAS_API_KEY', view_id=123, max_tickets=100))
    products = []
    for number, title, size, description in (
        (1, 'Metro', '13-inch', 'A compact everyday backpack. Fits a 13-inch laptop.'),
        (2, 'Daily', '15-inch', 'A work bag with a padded compartment for a 15-inch laptop.'),
        (3, 'Weekender', None, 'The padded laptop compartment fits laptops up to 16 inches. A luggage pass-through slides over your suitcase handle.'),
        (4, 'Slim', None, 'A compact bag with a 16-inch exterior height. Laptop compatibility is not specified.')):
        pid = 'gid://shopify/Product/' + str(number)
        fields = [] if size is None else [dict(id='gid://shopify/Metafield/' + str(number),
            namespace='custom', key='laptop_size', type='single_line_text_field', value=size)]
        products.append(dict(id=pid, title=title, handle=title.lower(), description=description,
            productType='Bags', vendor='PILON fictional store', tags=[], updatedAt='2026-11-01T00:00:00Z',
            options=[dict(id='gid://shopify/ProductOption/' + str(number), name='Color', values=['Black', 'Sand'])],
            metafields=_connection(fields), variants=_connection([
                dict(id='gid://shopify/ProductVariant/' + str(number * 10), title='Black', sku='DEMO-' + str(number),
                     selectedOptions=[dict(name='Color', value='Black')], metafields=_connection([]))])))
    definitions = [dict(id='gid://shopify/MetafieldDefinition/' + str(i), ownerType='PRODUCT',
                        namespace='custom', key=key, name=label, description=description,
                        type=dict(name='single_line_text_field'), validations=[])
                   for i, key, label, description in (
        (1, 'laptop_size', 'Laptop compatibility', 'Explicitly supported laptop screen sizes; not exterior bag dimensions.'),
        (2, 'weather_resistance', 'Weather resistance', 'Resistance to rain or other weather exposure.'))]
    shopify = dict(source_system='shopify', shop=config['shopify']['shop'], api_version='2026-10',
                   query='product_type:Bags', products=products, definitions=definitions,
                   complete=True, definitions_complete=True, incomplete_reasons=[], synthetic=True)
    tickets = []
    conversations = [
        (101, [(False, 'Does the Metro bag fit my 16-inch laptop?'),
               (True, 'Are you asking about the laptop compartment?'),
               (False, 'Yes, will a 16-inch laptop fit?')]),
        (102, [(False, 'Mon ordinateur de 16 pouces rentre dans ce sac ?')]),
        (103, [(False, 'Does it come in black?')]),
        (104, [(False, 'Can I attach it to my suitcase handle?')]),
        (105, [(False, 'Does it resist rain?')]),
        (106, [(False, 'Is it comfortable for a long walk?')]),
        (107, [(False, 'Will it fit?'), (True, 'Could you tell us what you want to carry?')]),
        (108, [(False, 'Does it fit a 13-inch laptop?')]),
        (109, [(True, 'We should add a free-shipping filter.')]),
    ]
    for tid, messages in conversations:
        tickets.append(dict(id=tid, created_datetime='2026-11-10T09:00:00Z', updated_datetime='2026-11-10T10:00:00Z',
            messages=[dict(id=tid * 10 + i, ticket_id=tid, from_agent=agent, public=True,
                           channel='chat', body_text=text, created_datetime=f'2026-11-10T09:{i:02d}:00Z')
                      for i, (agent, text) in enumerate(messages)]))
    tickets.append(dict(id=110, created_datetime='2026-11-10T09:00:00Z', updated_datetime='2026-11-10T10:00:00Z',
                        messages=[dict(id=1100, ticket_id=110, from_agent=True, public=False,
                                       channel='internal-note', body_text='Internal-only fixture.',
                                       created_datetime='2026-11-10T09:00:00Z')]))
    gorgias = dict(tenant=config['gorgias']['domain'], view_id=123, tickets=tickets, complete=True, synthetic=True)
    return config, shopify, gorgias


def supplied_reviews(model, demands):
    laptop = next(f['key'] for f in model['facets'] if f.get('metafield_key') == 'laptop_size')
    weather = next(f['key'] for f in model['facets'] if f.get('metafield_key') == 'weather_resistance')
    color = next(f['key'] for f in model['facets'] if f.get('option_name') == 'Color')
    cases = {
        101: ('Laptop compatibility', '16-inch', 'value_gap', laptop, None, None,
              'Reuse Laptop compatibility. Only 13-inch and 15-inch are observed; this question does not prove the Metro bag fits.'),
        102: ('Laptop compatibility', '16-inch', 'value_gap', laptop, None, None,
              'The French request asks for 16-inch laptop compatibility, the same value gap as the English request.'),
        103: ('Color', 'black', 'represented', color, 'Black', None,
              'Black is already an observed option value; do not propose a new color filter.'),
        104: ('Luggage pass-through', 'yes', 'attribute_gap', None, None, 'luggage_pass_through',
              'Ability to attach the bag to a suitcase handle is absent from the supplied structured model.'),
        105: ('Weather resistance', 'rain resistant', 'value_gap', weather, None, None,
              'The field is already defined, but has no observed values. Retain the request without inventing product support.'),
        106: ('Carry comfort', 'comfortable for long walks', 'attribute_gap', None, None, 'carry_comfort',
              'Comfort during long walks is requested but not described by an existing attribute. No product proof is assumed.'),
        107: ('Fit to clarify', None, 'unresolved', None, None, None,
              'The object and dimensions are unspecified; no laptop size or product compatibility can be inferred.'),
        108: ('Laptop compatibility', '13-inch', 'represented', laptop, '13-inch', None,
              'The requested 13-inch compatibility is already in the observed value domain.')}
    reviews = []
    for row in demands:
        label, value, state, key, matched, proposed, rationale = cases[int(row['source_ticket_id'])]
        span = row['customer_spans'][0]
        criterion = dict(label=label, value=value, assessment=state, fact_key=key, matched_value=matched,
                         proposed_key=proposed, category_refs=['Bags'], start=span['start'], end=span['end'],
                         quote=row['text'][span['start']:span['end']], rationale=rationale)
        # A repeat in the same thread is intentionally included to verify that the
        # aggregation counts one conversation, not two messages, for this need.
        criteria = [criterion]
        if int(row['source_ticket_id']) == 101:
            repeat = row['customer_spans'][1]
            criteria.append(dict(criterion, start=repeat['start'], end=repeat['end'], quote=repeat['quote']))
        reviews.append(dict(record_id=row['id'], interpretation=rationale, criteria=criteria))
    return reviews


def run_demo(output_dir, db):
    from ..loop.semantic import annotate_records, reviewed_benchmark
    from ..loop.worker import run_once
    from ..loop.enrichment import prepare_enrichment
    config, shopify, gorgias = source_fixtures()
    model, demands, catalog, manifest = prepare(config, shopify, gorgias)
    model['synthetic'] = True
    manifest['synthetic'] = True
    model['version'] = 'synthetic-shopify-gorgias-v2'
    # These are explicit fixtures, not an unadvertised production extraction rule.
    for row in catalog:
        if row.get('source_field') != 'description' or 'laptops up to 16 inches' not in row['text']:
            continue
        row['annotation_origin'] = 'synthetic_fixture'
        row['extractions'] = []
        for label, value, quote in (
            ('Laptop compatibility', '16-inch', 'The padded laptop compartment fits laptops up to 16 inches.'),
            ('Luggage pass-through', 'yes', 'A luggage pass-through slides over your suitcase handle.')):
            start = row['text'].index(quote)
            row['extractions'].append(dict(label=label, value=value, quote=quote, start=start, end=start + len(quote)))
    saved = save_snapshot(output_dir, model, demands, catalog, manifest)
    reviews = supplied_reviews(model, demands)
    annotated = annotate_records(model, demands, reviews)
    bp = reviewed_benchmark(model, annotated)
    bp['analysis'].update(execution='synthetic_fixture_replay', independent_audit=False,
                          inference_accounting='Supplied synthetic expectations; not a live model benchmark. No API calls.')
    queue = Queue(db)
    jid = queue.enqueue(model, annotated, options=dict(through='benchmark', prepared_benchmark=bp), synthetic=True)
    run_once(queue, job_id=jid)
    if queue.get(jid)['status'] != 'completed':
        raise ValueError('Commerce demo Benchmark failed; inspect the local job.')
    selection = [c['key'] for c in bp['candidates'] if c['gap_type'] in ('schema_gap', 'value_gap')]
    enrichment = prepare_enrichment(queue, jid, selection, catalog)
    run_once(queue, job_id=enrichment)
    if queue.get(enrichment)['status'] != 'completed':
        raise ValueError('Commerce demo enrichment failed; inspect the local job.')
    result = dict(synthetic=True, decisions='supplied_fixture_not_model_evaluation',
                  snapshot_id=saved['snapshot_id'], snapshot_path=saved['path'],
                  benchmark_job=jid, enrichment_job=enrichment,
                  conversations=len(demands), proposals=len(selection),
                  source_api_calls=0, inference_calls=0, store_writes=0,
                  url='http://127.0.0.1:8473/commerce',
                  benchmark_url='http://127.0.0.1:8473/jobs/' + jid + '#opportunities',
                  extract_url='http://127.0.0.1:8473/extract/' + enrichment,
                  induct_url='http://127.0.0.1:8473/induct/' + enrichment)
    write_text(Path(output_dir) / 'demo-result.json', canonical(result) + '\n')
    write_text(Path(output_dir) / 'supplied-reviews.json', canonical(reviews) + '\n')
    return result
