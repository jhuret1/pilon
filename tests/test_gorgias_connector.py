"""Gorgias fixtures only: no credentials, network, or paid inference."""

import base64
from copy import deepcopy
import json
import traceback
from urllib.parse import parse_qs, urlsplit

import pytest

from pilon.commerce.gorgias import GorgiasError, build_demands, fetch_gorgias


TENANT = 'sample-store.gorgias.com'
EMAIL = 'operator@example.invalid'
KEY = 'fixture-key-not-live'
START, END = '2026-11-01', '2026-11-30'


def message(id=11, text='Does this fit?', when='2026-11-03T10:00:00Z', agent=False, **extra):
    return dict(id=id, body_text=text, created_datetime=when, from_agent=agent, public=True, **extra)


def ticket(id=1, messages=None, **extra):
    return dict(id=id, created_datetime='2026-10-01T10:00:00Z',
                updated_datetime='2026-12-01T10:00:00Z',
                messages=[message()] if messages is None else messages, **extra)


def snapshot(*tickets, **extra):
    return dict(tenant=TENANT, tickets=list(tickets), complete=True, **extra)


def build(data, **kwargs):
    return build_demands(data, category='Bags', window_start=kwargs.get('start', START),
                         window_end=kwargs.get('end', END))


def page(rows, cursor=None):
    return dict(data=rows, meta=dict(next_cursor=cursor))


class Transport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, *, headers, json_body):
        parts = urlsplit(url)
        assert method == 'GET'
        assert parts.scheme == 'https' and parts.hostname == TENANT
        assert parts.username is None and parts.password is None and parts.port is None
        assert parts.path in ('/api/tickets', '/api/messages')
        assert headers == {
            'Authorization': 'Basic ' + base64.b64encode(f'{EMAIL}:{KEY}'.encode()).decode(),
            'Accept': 'application/json',
        }
        assert json_body is None
        self.calls.append((parts.path, parse_qs(parts.query)))
        assert self.responses, 'Unexpected request'
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return deepcopy(response)


def fetch(transport, **kwargs):
    return fetch_gorgias(domain=TENANT, email=EMAIL, api_key=KEY, request=transport, **kwargs)


def test_fetch_basic_auth_and_nested_cursor_pagination():
    transport = Transport(
        page([ticket()], 'tickets-next+/='),
        page([message(11)], 'messages-next+/='),
        page([message(12, 'And a padded strap?', '2026-11-04T10:00:00Z')]),
        page([ticket(2)], None),
        page([message(21, 'Une poche étanche ?')]),
    )
    result = fetch(transport, view_id=7)
    assert result['complete'] is True
    assert result['incomplete_reasons'] == []
    assert result['tenant'] == TENANT
    assert result['tickets_fetched'] == 2 and result['messages_fetched'] == 3
    assert result['ticket_pages'] == 2 and result['message_pages'] == 3
    assert [m['id'] for m in result['tickets'][0]['messages']] == [11, 12]
    assert transport.calls[0] == ('/api/tickets', {
        'limit': ['100'], 'order_by': ['updated_datetime:desc'], 'trashed': ['false'], 'view_id': ['7']})
    assert transport.calls[1] == ('/api/messages', {
        'limit': ['100'], 'order_by': ['created_datetime:asc'], 'ticket_id': ['1']})
    assert transport.calls[2][1]['cursor'] == ['messages-next+/=']
    assert transport.calls[3][1]['cursor'] == ['tickets-next+/=']
    assert transport.calls[3][1]['view_id'] == ['7']
    assert not transport.responses


def test_messages_are_never_capped_to_first_or_embedded_page():
    embedded = ticket(messages=[message(999, 'Never use the embedded preview')])
    transport = Transport(page([embedded]),
                          page([message(i) for i in range(1, 101)], 'second'),
                          page([message(i) for i in range(101, 201)], 'third'),
                          page([message(201)]))
    result = fetch(transport, max_tickets=1)
    assert result['complete'] is True
    assert result['messages_fetched'] == 201
    assert len(result['tickets'][0]['messages']) == 201
    assert 999 not in [m['id'] for m in result['tickets'][0]['messages']]


@pytest.mark.parametrize('tail, cursor, complete', [([], None, True), ([], 'next', False), ([ticket(2)], None, False)])
def test_ticket_bound_reports_completeness(tail, cursor, complete):
    transport = Transport(page([ticket(), *tail], cursor), page([message()]))
    result = fetch(transport, max_tickets=1)
    assert result['complete'] is complete
    assert result['incomplete_reasons'] == ([] if complete else ['max_tickets'])
    assert result['tickets_fetched'] == 1 and len(transport.calls) == 2
    records, manifest = build(result)
    assert len(records) == 1 and manifest['complete'] is complete


def test_zero_bound_and_empty_account_are_distinct():
    transport = Transport()
    zero = fetch(transport, max_tickets=0)
    assert zero['tickets'] == [] and zero['complete'] is False and not transport.calls
    empty = fetch(Transport(page([])))
    assert empty['tickets'] == [] and empty['complete'] is True


@pytest.mark.parametrize('domain', ['evil.example', 'sample-store.gorgias.com.evil.example',
    'user:pass@sample-store.gorgias.com', 'https://sample-store.gorgias.com',
    'sample-store.gorgias.com:443', 'sample-store.gorgias.com/path',
    'x.y.gorgias.com', '-bad.gorgias.com', 'bad-.gorgias.com',
    'sample-store.gorgias.com\n', '//evil.example', 'sample_store', '', None])
def test_rejects_non_tenant_hosts_before_any_request(domain):
    transport = Transport()
    with pytest.raises(GorgiasError):
        fetch_gorgias(domain=domain, email=EMAIL, api_key=KEY, request=transport)
    assert not transport.calls


def test_hostname_and_bare_tenant_are_normalized():
    for domain in ('SAMPLE-STORE.GORGIAS.COM', 'sample-store'):
        result = fetch_gorgias(domain=domain, email=EMAIL, api_key=KEY, request=Transport(page([])))
        assert result['tenant'] == TENANT


@pytest.mark.parametrize('kwargs', [{'max_tickets': -1}, {'max_tickets': True}, {'max_tickets': 1.5},
                                  {'view_id': 0}, {'view_id': False}, {'view_id': '7'}])
def test_invalid_bounds_make_no_calls(kwargs):
    transport = Transport()
    with pytest.raises(GorgiasError):
        fetch(transport, **kwargs)
    assert not transport.calls


@pytest.mark.parametrize('email,key', [('', KEY), (EMAIL, ''), ('name:password', KEY),
                                     ('bad\nheader', KEY), (EMAIL, KEY + '\r')])
def test_invalid_credentials_do_not_echo_input(email, key):
    with pytest.raises(GorgiasError) as error:
        fetch_gorgias(domain=TENANT, email=email, api_key=key, request=Transport())
    assert KEY not in str(error.value)


@pytest.mark.parametrize('nested', [False, True])
def test_repeated_cursor_fails_instead_of_looping(nested):
    responses = ([page([ticket()]), page([message()], 'repeat'), page([], 'repeat')] if nested
                 else [page([], 'repeat'), page([], 'repeat')])
    with pytest.raises(GorgiasError, match='Repeated'):
        fetch(Transport(*responses))


def test_longer_cursor_cycle_is_rejected_even_at_ticket_bound():
    transport = Transport(page([], 'a'), page([], 'b'), page([ticket()], 'a'))
    with pytest.raises(GorgiasError, match='Repeated'):
        fetch(transport, max_tickets=1)


@pytest.mark.parametrize('mode', ['empty_tickets', 'duplicate_tickets', 'messages'])
def test_global_request_budget_stops_unique_cursors_without_partial_snapshot(mode):
    if mode == 'empty_tickets':
        responses = [page([], f'{KEY}-ticket-{i}') for i in range(1001)]
    elif mode == 'duplicate_tickets':
        responses = [page([ticket()], 'first'), page([])]
        responses += [page([ticket()], f'{KEY}-ticket-{i}') for i in range(999)]
    else:
        responses = [page([ticket()])]
        responses += [page([message(i + 1)], f'{KEY}-message-{i}') for i in range(1000)]
    transport = Transport(*responses)
    with pytest.raises(GorgiasError, match='1000-request safety limit') as error:
        fetch(transport)
    assert len(transport.calls) == 1000
    assert len(transport.responses) == 1
    assert 'no snapshot was produced' in str(error.value)
    rendered = ''.join(traceback.format_exception(error.value))
    assert KEY not in rendered and EMAIL not in rendered


def test_fetch_may_finish_on_exact_global_request_boundary():
    transport = Transport(*[page([], f'ticket-{i}') for i in range(999)], page([]))
    result = fetch(transport)
    assert result['complete'] is True
    assert result['ticket_pages'] == 1000
    assert not transport.responses


@pytest.mark.parametrize('bad_page', [[], {}, {'data': [], 'meta': None},
    {'data': {}, 'meta': {}}, {'data': [], 'meta': {'next_cursor': 7}},
    {'data': [], 'meta': {'next_cursor': ''}},
    {'data': [message(i) for i in range(1, 101)], 'meta': {}}])
def test_malformed_nested_pages_never_claim_completion(bad_page):
    with pytest.raises(GorgiasError):
        fetch(Transport(page([ticket()]), bad_page))


def test_optional_cursor_absent_on_short_final_page():
    result = fetch(Transport({'data': [], 'meta': {}}))
    assert result['complete'] is True


def test_transport_errors_are_sanitized_and_no_partial_result_is_returned():
    secret = f'{EMAIL} {KEY} Authorization: Basic secret-header'
    transport = Transport(page([ticket()]), page([message()], 'second'), RuntimeError(secret))
    with pytest.raises(GorgiasError) as error:
        fetch(transport)
    rendered = ''.join(traceback.format_exception(error.value))
    assert EMAIL not in rendered and KEY not in rendered and 'secret-header' not in rendered
    assert 'no snapshot' in str(error.value)


def test_default_transport_is_imported_lazily_and_mocked(monkeypatch):
    from pilon.commerce import http
    transport = Transport(page([]))
    monkeypatch.setattr(http, 'request_json', transport)
    assert fetch_gorgias(domain=TENANT, email=EMAIL, api_key=KEY)['complete'] is True
    assert len(transport.calls) == 1


def test_fetch_deduplicates_tickets_and_messages_across_pages():
    transport = Transport(page([ticket()], 'second'), page([message()], 'messages'),
                          page([message(), message(12)]), page([ticket()]))
    result = fetch(transport)
    assert result['duplicate_messages'] == 1 and result['duplicate_tickets'] == 1
    assert result['tickets_fetched'] == 1 and result['messages_fetched'] == 2
    assert result['complete'] is True


@pytest.mark.parametrize('where', ['ticket', 'message', 'different_ticket', 'identity_only'])
def test_fetch_conflicting_source_ids_are_rejected(where):
    if where == 'ticket':
        changed = {**ticket(), 'updated_datetime': '2026-12-02T00:00:00Z'}
        transport = Transport(page([ticket(), changed]))
    elif where == 'different_ticket':
        transport = Transport(page([ticket()]), page([message(ticket_id=2)]))
    elif where == 'identity_only':
        transport = Transport(page([ticket()]), page([message(sender={'name': 'Alice'}),
                                                      message(sender={'name': 'Bob'})]))
    else:
        transport = Transport(page([ticket()]), page([message(), message(text='Conflicting demand')]))
    with pytest.raises(GorgiasError):
        fetch(transport)


def test_fetch_removes_contacts_urls_metadata_and_echoed_credentials():
    token = base64.b64encode(f'{EMAIL}:{KEY}'.encode()).decode()
    raw = message(text=f'Ana García: fit? {EMAIL}, {KEY}, Basic {token}',
                  sender={'name': 'Ana García', 'email': 'ana@example.invalid'},
                  source={'from': {'name': 'Ana García', 'address': 'ana@example.invalid'}},
                  headers={'Authorization': KEY}, meta={'customer_id': 'private-id'},
                  body_url='https://private.invalid/archive', attachments=[{'url': 'private-photo'}])
    data = ticket(messages=[], customer={'name': 'Ana García', 'email': 'ana@example.invalid'})
    result = fetch(Transport(page([data]), page([raw])))
    encoded = json.dumps(result, ensure_ascii=False)
    for secret in (EMAIL, KEY, token, 'Ana García', 'ana@example.invalid', 'private-id',
                   'private.invalid', 'private-photo', 'Authorization', 'customer', 'sender'):
        assert secret not in encoded
    assert set(result['tickets'][0]) == {'id', 'created_datetime', 'updated_datetime', 'messages'}
    assert result['tickets'][0]['messages'][0]['body_text'].startswith('[NAME]: fit?')


def test_multilingual_followups_count_once_and_preserve_exact_customer_spans():
    bodies = ['Bonjour, une poche étanche ?', '¿Cabe un portátil de 16 pulgadas?', '还有蓝色吗？',
              '¿Cabe un portátil de 16 pulgadas?']
    messages = [message(i + 11, body, f'2026-11-0{i + 1}T10:00:00Z') for i, body in enumerate(bodies)]
    messages += [message(21, 'Staff says waterproof; this is not product evidence.',
                         '2026-11-02T11:00:00Z', True)]
    records, manifest = build(snapshot(ticket(messages=list(reversed(messages)))))
    record, = records
    assert record['text'] == '\n\n'.join(bodies)
    assert record['count'] == 1 and record['count_basis'] == 'distinct_conversation'
    assert record['role'] == 'demand' and record['source'] == 'gorgias'
    assert record['date'] == '2026-11-01'
    assert record['id'] == f'gorgias:{TENANT}:ticket:1'
    assert manifest['conversations'] == 1 and manifest['customer_messages'] == 4
    assert len(record['customer_spans']) == 4
    for span, body in zip(record['customer_spans'], bodies):
        assert record['text'][span['start']:span['end']] == span['quote'] == body
        assert span['role'] == 'customer'
    assert record['quote_policy'] == 'within_one_customer_span'
    assert record['source_message_ids'] == [f'gorgias:{TENANT}:message:{i}' for i in range(11, 15)]
    assert 'Staff says' not in record['text']
    assert record['conversation_context'][0]['context_only'] is True
    assert record['conversation_context'][0]['role'] == 'agent'


def test_prior_customers_and_staff_preserve_followup_context_without_new_demand():
    messages = [
        message(1, 'I need a backpack.', '2026-10-01T09:00:00Z'),
        message(2, 'For a laptop?', '2026-10-02T09:00:00Z', True),
        message(3, '16 inches?', '2026-11-01T10:00:00Z'),
        message(4, 'Which color?', '2026-11-01T11:00:00Z', True),
        message(5, 'Blue.', '2026-11-01T12:00:00Z'),
        message(6, 'Post-demand reply.', '2026-11-02T09:00:00Z', True),
        message(7, 'Future question', '2026-12-01T09:00:00Z'),
    ]
    records, manifest = build(snapshot(ticket(messages=messages)))
    record, = records
    assert record['text'] == '16 inches?\n\nBlue.' and record['count'] == 1
    assert [entry['text'] for entry in record['conversation_context']] == [
        'I need a backpack.', 'For a laptop?', 'Which color?']
    assert [entry['role'] for entry in record['conversation_context']] == ['customer', 'agent', 'agent']
    assert all(entry['context_only'] is True for entry in record['conversation_context'])
    assert manifest['customer_messages'] == 2 and manifest['context_messages'] == 3
    assert manifest['excluded_messages'] == {'agent_outside_context': 1, 'customer_outside_window': 1}


def test_history_and_demand_are_not_silently_capped():
    messages = [message(i, f'Prior context {i}', '2026-10-01T10:00:00Z', True) for i in range(1, 201)]
    messages += [message(i, f'Customer followup {i}') for i in range(201, 401)]
    records, _ = build(snapshot(ticket(messages=messages)))
    record, = records
    assert len(record['conversation_context']) == 200 and len(record['customer_spans']) == 200
    assert record['count'] == 1


@pytest.mark.parametrize('messages', [
    [message(agent=True)], [message(channel='internal-note')],
    [{**message(), 'public': False}], [{**message(), 'public': None}],
    [message(text='   \n')], [{**message(), 'from_agent': None}],
    [{**message(), 'from_agent': 'false'}], [{**message(), 'from_agent': 0}],
    [{key: value for key, value in message().items() if key != 'from_agent'}],
    [{key: value for key, value in message().items() if key != 'public'}],
    [message(text=None, body_html='<p>HTML is not silently converted</p>')],
    [message(when='not-a-date')], [message(deleted_datetime='2026-11-04T10:00:00Z')],
    [message(source={'type': 'internal-note'})],
])
def test_ineligible_only_tickets_do_not_become_demands(messages):
    records, manifest = build(snapshot(ticket(messages=messages)))
    assert records == [] and manifest['tickets_without_demand'] == 1
    assert sum(manifest['excluded_messages'].values()) == 1


@pytest.mark.parametrize('flags', [{'rule_id': 123}, {'via': 'rule'}, {'automated': True},
    {'is_automated': True}, {'is_bot': True}, {'sender': {'type': 'bot'}},
    {'sender': {'name': 'Gorgias Bot'}}, {'meta': {'is_auto_reply': True}},
    {'headers': {'Auto-Submitted': 'auto-replied'}}])
def test_explicit_automation_never_enters_text_or_context(flags):
    messages = [message(1, 'Automated noise', **flags),
                message(2, 'Automated staff noise', agent=True, **flags), message(3, 'Real question')]
    records, manifest = build(snapshot(ticket(messages=messages)))
    assert records[0]['text'] == 'Real question'
    assert records[0]['conversation_context'] == []
    assert manifest['excluded_messages']['automated'] == 2


def test_api_via_is_not_assumed_to_be_a_bot():
    records, _ = build(snapshot(ticket(messages=[message(via='api')])) )
    assert len(records) == 1


def test_known_names_email_phone_and_identifying_metadata_are_redacted():
    messages = [
        message(11, 'Ana García: ¿16 pulgadas? ana@example.org +33 6 12 34 56 78',
                sender={'name': 'Ana García', 'firstname': 'Ana', 'lastname': 'García'},
                source={'from': {'address': 'ana@example.org', 'name': 'Ana García'}},
                meta={'private': 'private-metadata'}),
        message(12, 'Ana, call (415) 555-2671 — Élodie', '2026-11-03T11:00:00Z', True,
                sender={'name': 'Élodie', 'email': 'staff@example.org'}),
        message(13, 'Merci Élodie. Ana', '2026-11-03T12:00:00Z'),
    ]
    data = snapshot(ticket(messages=messages, customer={'name': 'Ana García', 'external_id': 'private-customer-id',
                                                       'email': 'ana@example.org', 'phone': '+33 6 12 34 56 78'}))
    untouched = deepcopy(data)
    records, manifest = build(data)
    encoded = json.dumps(records, ensure_ascii=False)
    for secret in ('Ana', 'García', 'Élodie', 'ana@example.org', 'staff@example.org',
                   '12 34 56 78', '555-2671', 'private-metadata', 'private-customer-id'):
        assert secret not in encoded
    assert '[NAME]' in encoded and '[PHONE]' in encoded
    assert '16 pulgadas' in records[0]['text']
    assert data == untouched
    assert manifest['redaction']['anonymization_guaranteed'] is False
    assert 'customer' not in records[0] and 'sender' not in records[0] and 'contact' not in records[0]


def test_unknown_emails_and_common_international_phones_are_redacted():
    records, _ = build(snapshot(ticket(messages=[message(text='Contact foo.bar+bags@example.co.uk or +1 (415) 555-2671. Size 16 inches.')])) )
    assert records[0]['text'] == 'Contact [EMAIL] or [PHONE]. Size 16 inches.'


def test_multilingual_known_names_and_case_matching_are_safe():
    rows = [message(1, 'ipek asks for 16 inches', sender={'name': 'İpek Yılmaz'}),
            message(2, '李雷想要蓝色。', sender={'name': '李雷'}),
            message(3, 'ANA would like blue.', sender={'name': 'Ana García'})]
    record, = build(snapshot(ticket(messages=rows)))[0]
    assert record['text'] == '[NAME] asks for 16 inches\n\n[NAME]想要蓝色。\n\n[NAME] would like blue.'


def test_parenthesized_phone_is_redacted_without_corrupting_iso_date():
    record, = build(snapshot(ticket(messages=[message(text='On 2026-11-01 call (415) 555-2671.')])))[0]
    assert record['text'] == 'On 2026-11-01 call [PHONE].'


def test_manifest_retains_safe_fetch_counts_and_bound_reason():
    data = fetch(Transport(page([ticket()], 'next'), page([message(), message()])), max_tickets=1)
    _, manifest = build(data)
    assert manifest['fetch_counts']['duplicate_messages'] == 1
    assert manifest['fetch_counts']['tickets_fetched'] == 1
    assert manifest['incomplete_reasons'] == ['max_tickets']


def test_stripped_text_avoids_quoted_agent_threads_and_archived_body_fetches():
    messages = [message(text=None, stripped_text='Does it fit?', body_url='https://private.invalid/body'),
                message(12, 'Question\nOn Tuesday Agent wrote: fabricated proof', stripped_text='Question')]
    result = fetch(Transport(page([ticket()]), page(messages)))
    record, = build(result)[0]
    assert record['text'] == 'Does it fit?\n\nQuestion'
    assert 'fabricated proof' not in json.dumps(record)
    assert result['tickets'][0]['messages'][0]['text_source'] == 'stripped_text'


def test_empty_stripped_text_does_not_fall_back_to_quoted_history():
    records, manifest = build(snapshot(ticket(messages=[message(text='Old staff quote', stripped_text='')])) )
    assert records == [] and manifest['excluded_messages']['empty'] == 1


def test_time_window_uses_customer_time_not_ticket_created_or_updated():
    messages = [message(1, 'Before', '2026-10-31T23:59:59Z'),
                message(2, 'At start', '2026-11-01T00:00:00Z'),
                message(3, 'At end', '2026-11-30T23:59:59.999999Z'),
                message(4, 'After', '2026-12-01T00:00:00Z')]
    records, _ = build(snapshot(ticket(messages=messages)))
    record, = records
    assert record['date'] == '2026-11-01' and record['text'] == 'At start\n\nAt end'
    assert record['conversation_context'][0]['text'] == 'Before'
    assert 'After' not in json.dumps(record)


def test_offsets_naive_timestamps_and_exact_timestamp_bounds():
    messages = [message(1, 'Too early', '2026-11-01T00:30:00+01:00'),
                message(2, 'Included naive UTC', '2026-11-01T00:00:00'),
                message(3, 'Included offset', '2026-11-01T02:00:00+01:00'),
                message(4, 'Too late', '2026-11-01T01:00:00.000001Z')]
    record, = build(snapshot(ticket(messages=messages)), start='2026-11-01T00:00:00Z', end='2026-11-01T01:00:00Z')[0]
    assert record['text'] == 'Included naive UTC\n\nIncluded offset'
    assert record['last_customer_datetime'] == '2026-11-01T01:00:00Z'


@pytest.mark.parametrize('start,end', [('bad', END), (START, 'bad'), ('2026-12-01', END), ('2026-02-30', END)])
def test_invalid_window_fails_without_echo(start, end):
    with pytest.raises(GorgiasError):
        build(snapshot(ticket()), start=start, end=end)


def test_build_dedup_ordering_idempotence_and_revision():
    one, two = message(9, 'First'), message(10, 'Second')
    data = snapshot(ticket(messages=[two, one, deepcopy(one)]), ticket(messages=[two]))
    untouched = deepcopy(data)
    records, manifest = build(data)
    assert data == untouched
    assert manifest['duplicate_tickets'] == 1 and manifest['duplicate_messages'] == 2
    assert records[0]['text'] == 'First\n\nSecond' and records[0]['count'] == 1
    assert build(data) == (records, manifest)
    clean_records, _ = build(snapshot(ticket(messages=[one, two])))
    assert clean_records == records
    changed, _ = build(snapshot(ticket(messages=[one, {**two, 'body_text': 'Edited'}])))
    assert changed[0]['id'] == records[0]['id']
    assert changed[0]['revision'] != records[0]['revision']
    assert records[0]['revision'] == 'sha256:' + records[0]['content_digest']


def test_context_changes_revision_but_not_demand_text():
    first = message(1, 'Which product?', '2026-11-02T10:00:00Z', True)
    a = build(snapshot(ticket(messages=[first, message(2, '16 inches?')])))[0][0]
    b = build(snapshot(ticket(messages=[{**first, 'body_text': 'Which backpack?'}, message(2, '16 inches?')])))[0][0]
    assert a['text'] == b['text'] and a['id'] == b['id'] and a['revision'] != b['revision']


def test_tenant_namespace_prevents_collisions():
    a = build(snapshot(ticket()))[0][0]
    data = snapshot(ticket())
    data['tenant'] = 'another-store.gorgias.com'
    b = build(data)[0][0]
    assert a['id'] != b['id'] and a['source_message_ids'] != b['source_message_ids']


@pytest.mark.parametrize('data', [
    snapshot(ticket(messages=[message(), message(text='Different')])),
    snapshot(ticket(messages=[message(sender={'name': 'Alice'}), message(sender={'name': 'Bob'})])),
    snapshot(ticket(), ticket(2)),
    snapshot(ticket(messages=[message(ticket_id=2)])),
    snapshot(ticket(), {**ticket(), 'updated_datetime': '2026-12-02T00:00:00Z'}),
])
def test_build_rejects_conflicting_message_or_ticket_ids(data):
    with pytest.raises(GorgiasError):
        build(data)


def test_fetch_to_build_preserves_filter_reasons_after_metadata_removal():
    rows = [message(1, 'Rule noise', rule_id=7), message(2, 'Bot noise', sender={'type': 'bot'}),
            message(3, 'Private note', source={'type': 'internal-note'}), message(4, 'Human question')]
    data = fetch(Transport(page([ticket()]), page(rows)))
    records, manifest = build(data)
    assert records[0]['text'] == 'Human question'
    assert manifest['excluded_messages'] == {'automated': 2, 'internal_or_nonpublic': 1}


def test_missing_completeness_is_not_promoted_to_complete():
    data = snapshot(ticket())
    del data['complete']
    _, manifest = build(data)
    assert manifest['complete'] is False


def test_message_order_handles_fractional_seconds_and_numeric_ids():
    rows = [message(10, 'Third', '2026-11-03T10:00:00.1Z'),
            message(9, 'Second', '2026-11-03T10:00:00Z'),
            message(2, 'First', '2026-11-03T10:00:00Z')]
    data = fetch(Transport(page([ticket()]), page(rows)))
    assert [m['id'] for m in data['tickets'][0]['messages']] == [2, 9, 10]
    assert build(data)[0][0]['text'] == 'First\n\nSecond\n\nThird'
