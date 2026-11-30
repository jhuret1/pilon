"""Read-only Gorgias conversation import; no model calls or inferred demands.

Official protocol references:
https://developers.gorgias.com/reference/authentication
https://developers.gorgias.com/reference/pagination
https://developers.gorgias.com/reference/list-tickets
https://developers.gorgias.com/reference/list-messages
https://developers.gorgias.com/reference/the-ticketmessage-object

``fetch_gorgias`` returns a redacted snapshot with ``tenant`` (full hostname),
``tickets`` ({id, created_datetime, updated_datetime, messages}), ``complete``,
``incomplete_reasons`` and integer fetch/page/duplicate counts. Message fields
are explicitly allowlisted; customer/contact objects, headers, URLs and arbitrary
metadata never leave the importer. ``complete`` means pagination exhausted for
the selected view, not a transactionally consistent or all-time account export.
All selected tickets' message pages are fetched, without a hidden message cap.
A global 1,000-page request safety limit covers ticket and message pagination;
needing another page raises a sanitized error instead of returning partial data.

Snapshot keys: schema_version=1, source=gorgias, tenant, tickets, complete,
incomplete_reasons ([] or [max_tickets]), max_tickets, view_id, tickets_fetched,
messages_fetched, ticket_pages, message_pages, duplicate_tickets,
duplicate_messages. Each message has id, created_datetime (UTC ISO or None),
from_agent (bool or None), public, internal, automated, deleted, body_text
(redacted plain text or None), text_source (stripped_text or body_text).

``build_demands`` also accepts raw offline Gorgias tickets in that snapshot shape.
It returns (records, manifest). Each record has role=demand, source=gorgias,
count=1, count_basis=distinct_conversation, a tenant/ticket namespaced ID, and
SHA-256 revision/content_digest. ``text`` joins exact redacted customer bodies
with two newlines. ``customer_spans`` contain role, source_message_id,
created_datetime, start, end and quote; offsets are Python characters, end
exclusive. A demand quote MUST fit within ONE customer span, never cross spans.
``conversation_context`` contains context_only=True human agent replies and
prior out-of-window customer messages, explicitly labelled role=agent/customer.
All eligible history through the last selected customer message is retained,
without a hidden context cap. This field is neither demand nor product proof.

Windows are inclusive UTC dates or ISO timestamps; naive Gorgias timestamps
are interpreted as UTC. Date comes from the first in-window customer message.
No semantic classification is attempted: category is supplied by the caller.
Redaction is best effort, not a guarantee of anonymization. Stripped plain text
is preferred (excludes email signatures/quoted threads); HTML/attachments and
archived body URLs are never fetched. Explicit automation signals are excluded;
unmarked automation and unmarked quotations cannot be perfectly identified.

Manifest keys: schema_version, source, tenant, category, complete,
incomplete_reasons, fetch_counts (available snapshot counts above), window_start,
window_end, window_semantics=UTC_inclusive, tickets_seen, records, conversations,
tickets_without_demand, messages_seen, customer_messages, context_messages,
duplicate_tickets, duplicate_messages, excluded_messages (reason -> count),
count_basis, quote_policy, context_policy, redaction, content_digest. Build-time
duplicate counts are separate from fetch_counts because fetching already dedups.
No fetched-at timestamp participates in the content digest or revision.
"""

import base64
from collections import Counter
from datetime import datetime, time, timezone
from hashlib import sha256
import json
import re
from urllib.parse import urlencode


class GorgiasError(ValueError):
    """Display-safe validation/transport failure, without source payloads."""


_MAX_FETCH_REQUESTS = 1000
_TENANT = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
_EMAIL = re.compile(r"(?<![\w.+-])[\w.!#$%&'*+/=?^`{|}~-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)
_PHONE = re.compile(r"(?<!\w)(?:\+?\d|\(\d)(?:[\d .()\-\u00a0]{5,}\d)(?!\w)")
_CJK = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]')
_NAMES = {'name', 'firstname', 'lastname', 'first_name', 'last_name', 'full_name'}
_CONTACTS = {'email', 'phone', 'phone_number', 'address', 'external_id'}
_AUTOMATION = {'rule', 'rules', 'bot', 'automation', 'automated', 'auto-reply',
               'auto_reply', 'ai-agent', 'ai_agent', 'system', 'campaign'}
_REDACTION = {
    'method': 'common_email_phone_and_known_identity_values',
    'identifying_metadata': 'omitted',
    'anonymization_guaranteed': False,
}


def _tenant(domain):
    if not isinstance(domain, str):
        raise GorgiasError('Expected a Gorgias tenant hostname or subdomain.')
    domain = domain.lower()
    slug = domain[:-12] if domain.endswith('.gorgias.com') else domain
    if not _TENANT.fullmatch(slug):
        raise GorgiasError('Expected a single tenant under gorgias.com; URLs are not accepted.')
    return slug + '.gorgias.com'


def _id(value):
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,30}', value):
        value = int(value)
    if type(value) is not int or value < 1:
        raise GorgiasError('Missing or invalid Gorgias source ID.')
    return value


def _timestamp(value):
    if not isinstance(value, str) or not re.match(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:', value):
        raise GorgiasError('Invalid Gorgias message timestamp.')
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return result.replace(tzinfo=result.tzinfo or timezone.utc).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise GorgiasError('Invalid Gorgias message timestamp.') from None


def _iso(value):
    return value.isoformat().replace('+00:00', 'Z')


def _optional_timestamp(value):
    if value is None:
        return None
    return _iso(_timestamp(value))


def _boundary(value, *, end=False):
    try:
        if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            day = datetime.strptime(value, '%Y-%m-%d').date()
            return datetime.combine(day, time.max if end else time.min, timezone.utc)
        return _timestamp(value)
    except ValueError:
        raise GorgiasError('Expected an ISO date or timestamp for the demand window.') from None


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    except (ValueError, TypeError):
        raise GorgiasError('Invalid Gorgias JSON data.') from None


def _deduplicate(rows, seen):
    """Compare before redaction so conflicting identity-only edits are caught."""
    unique, duplicates = [], 0
    for row in rows:
        if not isinstance(row, dict):
            raise GorgiasError('Expected Gorgias source objects.')
        key = _id(row.get('id'))
        canonical = _canonical({**row, 'id': key})
        if key in seen:
            if seen[key] != canonical:
                raise GorgiasError('Conflicting versions of the same Gorgias source ID.')
            duplicates += 1
        else:
            seen[key] = canonical
            unique.append(row)
    return unique, duplicates


def _identities(ticket, messages):
    """Read only identity-bearing subtrees, not arbitrary product metadata."""
    values = {}

    def visit(obj):
        if isinstance(obj, list):
            for item in obj:
                visit(item)
        elif isinstance(obj, dict):
            for key, value in obj.items():
                if isinstance(value, str) and value.strip():
                    if key in _NAMES:
                        values[value.strip()] = '[NAME]'
                        # Full-name metadata often omits separate first/last names.
                        for part in value.split():
                            if len(part) > 1:
                                values[part] = '[NAME]'
                    elif key in _CONTACTS:
                        values[value.strip()] = '[CONTACT]'
                elif isinstance(value, (dict, list)):
                    visit(value)

    visit(ticket.get('customer'))
    for message in messages:
        for key in ('sender', 'receiver', 'customer', 'source', 'auth_customer_identity'):
            visit(message.get(key))
    return values


def _redactor(values, secrets=()):
    # One substitution pass avoids replacing a name inside a redaction marker.
    entries = dict(values)
    entries.update({secret: '[CREDENTIAL]' for secret in secrets if secret})
    known = None
    replacements = []
    if entries:
        parts = []
        for value in sorted(entries, key=lambda s: (-len(s), s)):
            pattern = re.escape(value)
            if value not in secrets and not _CJK.search(value):
                pattern = r'(?<!\w)' + pattern + r'(?!\w)'
            parts.append('(' + pattern + ')')
            replacements.append(entries[value])
        known = re.compile('|'.join(parts), re.IGNORECASE)

    def redact(text):
        if known:
            # Regex IGNORECASE and Unicode casefold differ (notably Turkish I).
            text = known.sub(lambda match: replacements[match.lastindex - 1], text)
        text = _EMAIL.sub('[EMAIL]', text)
        return _PHONE.sub(lambda m: '[PHONE]' if 7 <= sum(c.isdigit() for c in m[0]) <= 15
                          and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', m[0]) else m[0], text)

    return redact


def _automated(message):
    if message.get('rule_id') is not None:
        return True
    for obj in (message, message.get('sender'), message.get('meta')):
        if not isinstance(obj, dict):
            continue
        if any(obj.get(key) is True for key in ('automated', 'is_automated', 'is_bot', 'bot', 'is_auto_reply')):
            return True
        for key in ('via', 'type', 'role'):
            value = obj.get(key)
            if isinstance(value, str) and value.lower() in _AUTOMATION:
                return True
    sender = message.get('sender')
    if isinstance(sender, dict) and str(sender.get('name', '')).lower() in {
            'bot', 'gorgias bot', 'ai agent', 'gorgias ai agent'}:
        return True
    headers = message.get('headers')
    if isinstance(headers, dict):
        for key, value in headers.items():
            if key.lower() == 'auto-submitted' and str(value).lower() not in ('no', ''):
                return True
    return False


def _clean_message(message, ticket_id, redact):
    if message.get('ticket_id') is not None and _id(message['ticket_id']) != ticket_id:
        raise GorgiasError('Gorgias message belongs to a different ticket.')
    field = 'stripped_text' if message.get('stripped_text') is not None else 'body_text'
    text = message.get(field)
    if text is not None and not isinstance(text, str):
        raise GorgiasError('Expected plain text in a Gorgias message.')
    source = message.get('source')
    internal = (message.get('internal') is True or message.get('channel') == 'internal-note'
                or (isinstance(source, dict) and source.get('type') == 'internal-note'))
    try:
        created = _optional_timestamp(message.get('created_datetime'))
    except GorgiasError:
        created = None
    return dict(id=_id(message.get('id')), created_datetime=created,
                from_agent=message.get('from_agent') if type(message.get('from_agent')) is bool else None,
                public=message.get('public') is True, internal=internal,
                automated=_automated(message), deleted=bool(message.get('deleted_datetime') or message.get('deleted')),
                body_text=redact(text) if text is not None else None,
                text_source=message.get('text_source') if message.get('text_source') in ('body_text', 'stripped_text') else field)


def _page(request, url, headers, seen_cursors):
    try:
        response = request('GET', url, headers=headers, json_body=None)
    except Exception:
        # Even injected transports may include Authorization/response bodies.
        raise GorgiasError('Gorgias read failed; no snapshot was produced. Check access or retry later.') from None
    if (not isinstance(response, dict) or not isinstance(response.get('data'), list)
            or not isinstance(response.get('meta'), dict)):
        raise GorgiasError('Invalid Gorgias paginated response; completeness is unknown.')
    rows, meta = response['data'], response['meta']
    # The docs call next_cursor optional. Missing on a full page is ambiguous.
    if 'next_cursor' not in meta and len(rows) >= 100:
        raise GorgiasError('Missing Gorgias pagination cursor on a full page.')
    cursor = meta.get('next_cursor')
    if cursor is not None:
        if not isinstance(cursor, str) or not cursor:
            raise GorgiasError('Invalid Gorgias pagination cursor.')
        if cursor in seen_cursors:
            raise GorgiasError('Repeated Gorgias pagination cursor.')
        seen_cursors.add(cursor)
    return rows, cursor


def fetch_gorgias(*, domain: str, email: str, api_key: str, max_tickets: int = 100,
                  view_id: int | None = None, request=None) -> dict:
    """Fetch selected tickets and all their messages using injected GET requests.

    max_tickets=0 makes no requests and returns explicitly incomplete. A bound
    reached with a next cursor or extra unique tickets is incomplete. Errors or
    malformed/repeating pagination raise GorgiasError, never return partial data.
    At most 1,000 page requests are made across all tickets and message lists;
    exhausting this safety budget raises GorgiasError before another request.
    The default transport is imported lazily from .http.request_json.
    """
    tenant = _tenant(domain)
    if (not isinstance(email, str) or not email.strip() or ':' in email
            or not isinstance(api_key, str) or not api_key.strip()
            or any(c in email + api_key for c in '\r\n')):
        raise GorgiasError('Gorgias email and API key are required and must be valid credentials.')
    if type(max_tickets) is not int or max_tickets < 0:
        raise GorgiasError('max_tickets must be a nonnegative integer.')
    if view_id is not None and (type(view_id) is not int or view_id < 1):
        raise GorgiasError('view_id must be a positive integer.')
    if request is None:
        from .http import request_json
        request = request_json
    if not callable(request):
        raise GorgiasError('Expected a callable Gorgias transport.')
    token = base64.b64encode((email + ':' + api_key).encode('utf-8')).decode('ascii')
    headers = {'Authorization': 'Basic ' + token, 'Accept': 'application/json'}
    base = 'https://' + tenant + '/api/'
    requests_made = 0

    def read_page(endpoint, query, cursors):
        nonlocal requests_made
        if requests_made >= _MAX_FETCH_REQUESTS:
            raise GorgiasError('Gorgias pagination exceeded the 1000-request safety limit; no snapshot was produced.')
        requests_made += 1
        return _page(request, base + endpoint + '?' + urlencode(query), headers, cursors)

    params = dict(limit=100, order_by='updated_datetime:desc', trashed='false')
    if view_id is not None:
        params['view_id'] = view_id
    tickets, seen_tickets, ticket_cursors, seen_messages = [], {}, set(), {}
    stats = dict(ticket_pages=0, message_pages=0, duplicate_tickets=0, duplicate_messages=0)
    complete = False
    while len(tickets) < max_tickets:
        rows, cursor = read_page('tickets', params, ticket_cursors)
        stats['ticket_pages'] += 1
        rows, duplicates = _deduplicate(rows, seen_tickets)
        stats['duplicate_tickets'] += duplicates
        remaining = max_tickets - len(tickets)
        for ticket in rows[:remaining]:
            ticket_id = _id(ticket['id'])
            message_params = dict(ticket_id=ticket_id, order_by='created_datetime:asc', limit=100)
            messages, message_cursors = [], set()
            while True:
                page, next_message = read_page('messages', message_params, message_cursors)
                stats['message_pages'] += 1
                # Include the parent in the comparison, even if ticket_id is omitted.
                for message in page:
                    if not isinstance(message, dict):
                        raise GorgiasError('Expected Gorgias message objects.')
                    if message.get('ticket_id') is not None and _id(message['ticket_id']) != ticket_id:
                        raise GorgiasError('Gorgias message belongs to a different ticket.')
                page, duplicates = _deduplicate([{**m, 'ticket_id': ticket_id} for m in page], seen_messages)
                stats['duplicate_messages'] += duplicates
                messages.extend(page)
                if next_message is None:
                    break
                message_params['cursor'] = next_message
            redact = _redactor(_identities(ticket, messages), (email, api_key, token, 'Basic ' + token))
            cleaned = [_clean_message(m, ticket_id, redact) for m in messages]
            cleaned.sort(key=lambda m: (_timestamp(m['created_datetime']) if m['created_datetime']
                                        else datetime.min.replace(tzinfo=timezone.utc), m['id']))
            tickets.append(dict(id=ticket_id,
                                created_datetime=_optional_timestamp(ticket.get('created_datetime')),
                                updated_datetime=_optional_timestamp(ticket.get('updated_datetime')),
                                messages=cleaned))
        if len(rows) > remaining or (len(tickets) == max_tickets and cursor is not None):
            break
        if cursor is None:
            complete = True
            break
        params['cursor'] = cursor
    return dict(schema_version=1, source='gorgias', tenant=tenant, tickets=tickets,
                complete=complete, incomplete_reasons=[] if complete else ['max_tickets'],
                max_tickets=max_tickets, view_id=view_id, tickets_fetched=len(tickets),
                messages_fetched=sum(len(t['messages']) for t in tickets), **stats)


def build_demands(snapshot, *, category: str, window_start: str, window_end: str):
    """Build deterministic demand records; see module docstring for field contract."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('tickets'), list):
        raise GorgiasError('Expected a Gorgias snapshot containing tickets.')
    tenant = _tenant(snapshot.get('tenant', snapshot.get('domain')))
    if not isinstance(category, str) or not category.strip():
        raise GorgiasError('A demand category is required.')
    start, end = _boundary(window_start), _boundary(window_end, end=True)
    if end < start:
        raise GorgiasError('Demand window end precedes its start.')
    tickets, ticket_meta, seen_messages = {}, {}, {}
    duplicate_tickets = duplicate_messages = 0
    for ticket in snapshot['tickets']:
        if not isinstance(ticket, dict) or not isinstance(ticket.get('messages'), list):
            raise GorgiasError('Expected Gorgias tickets with message lists.')
        ticket_id = _id(ticket.get('id'))
        meta = _canonical({k: v for k, v in ticket.items() if k != 'messages'} | {'id': ticket_id})
        if ticket_id in tickets:
            if ticket_meta[ticket_id] != meta:
                raise GorgiasError('Conflicting versions of the same Gorgias ticket.')
            duplicate_tickets += 1
        else:
            tickets[ticket_id] = {**ticket, 'id': ticket_id, 'messages': []}
            ticket_meta[ticket_id] = meta
        for message in ticket['messages']:
            if not isinstance(message, dict):
                raise GorgiasError('Expected Gorgias message objects.')
            if message.get('ticket_id') is not None and _id(message['ticket_id']) != ticket_id:
                raise GorgiasError('Gorgias message belongs to a different ticket.')
            unique, duplicates = _deduplicate([{**message, 'ticket_id': ticket_id}], seen_messages)
            duplicate_messages += duplicates
            tickets[ticket_id]['messages'].extend(unique)

    records, excluded = [], Counter()
    customer_count = context_count = 0
    for ticket_id, ticket in sorted(tickets.items()):
        redact = _redactor(_identities(ticket, ticket['messages']))
        timeline = []
        for raw in ticket['messages']:
            message = _clean_message(raw, ticket_id, redact)
            reason = None
            if message['deleted']:
                reason = 'deleted'
            elif message['internal'] or not message['public']:
                reason = 'internal_or_nonpublic'
            elif message['automated']:
                reason = 'automated'
            elif message['from_agent'] is None:
                reason = 'unknown_origin'
            elif message['body_text'] is None:
                reason = 'no_plain_text'
            elif not message['body_text'].strip():
                reason = 'empty'
            elif message['created_datetime'] is None:
                reason = 'invalid_datetime'
            if reason:
                excluded[reason] += 1
                continue
            timeline.append(message)
        timeline.sort(key=lambda m: (_timestamp(m['created_datetime']), m['id']))
        selected = []
        for index, message in enumerate(timeline):
            if message['from_agent'] is False:
                if start <= _timestamp(message['created_datetime']) <= end:
                    selected.append(index)
        if not selected:
            excluded['agent_without_demand'] += sum(m['from_agent'] is True for m in timeline)
            excluded['customer_outside_window'] += sum(m['from_agent'] is False for m in timeline)
            continue
        selected_set = set(selected)
        text, spans, context = '', [], []
        namespace = 'gorgias:' + tenant
        for index, message in enumerate(timeline):
            message_id = namespace + ':message:' + str(message['id'])
            if index not in selected_set:
                if index <= selected[-1]:
                    context.append(dict(role='agent' if message['from_agent'] else 'customer', source_message_id=message_id,
                                        created_datetime=message['created_datetime'], text=message['body_text'],
                                        context_only=True))
                else:
                    excluded['agent_outside_context' if message['from_agent'] else 'customer_outside_window'] += 1
            else:
                if spans:
                    text += '\n\n'
                offset = len(text)
                text += message['body_text']
                spans.append(dict(role='customer', source_message_id=message_id,
                                  created_datetime=message['created_datetime'], start=offset, end=len(text),
                                  quote=message['body_text']))
        record = dict(id=namespace + ':ticket:' + str(ticket_id), role='demand', source='gorgias',
                      category=category, date=spans[0]['created_datetime'][:10], text=text, count=1,
                      count_basis='distinct_conversation', source_ticket_id=ticket_id, tenant=tenant,
                      source_message_ids=[span['source_message_id'] for span in spans],
                      customer_spans=spans, conversation_context=context,
                      first_customer_datetime=spans[0]['created_datetime'],
                      last_customer_datetime=spans[-1]['created_datetime'],
                      quote_policy='within_one_customer_span', redaction=dict(_REDACTION))
        digest = sha256(_canonical(record).encode('utf-8')).hexdigest()
        record.update(content_digest=digest, revision='sha256:' + digest)
        records.append(record)
        customer_count += len(spans)
        context_count += len(context)
    complete = snapshot.get('complete') is True
    incomplete_reasons = ([] if complete else ['max_tickets']
                          if snapshot.get('incomplete_reasons') == ['max_tickets'] else ['snapshot_incomplete'])
    fetch_counts = {key: snapshot[key] for key in (
        'tickets_fetched', 'messages_fetched', 'ticket_pages', 'message_pages', 'duplicate_tickets', 'duplicate_messages')
        if type(snapshot.get(key)) is int and snapshot[key] >= 0}
    manifest = dict(schema_version=1, source='gorgias', tenant=tenant, category=category,
                    complete=complete, incomplete_reasons=incomplete_reasons, fetch_counts=fetch_counts,
                    window_start=_iso(start), window_end=_iso(end), window_semantics='UTC_inclusive',
                    tickets_seen=len(tickets), records=len(records), conversations=len(records),
                    tickets_without_demand=len(tickets) - len(records), messages_seen=len(seen_messages),
                    customer_messages=customer_count, context_messages=context_count,
                    duplicate_tickets=duplicate_tickets, duplicate_messages=duplicate_messages,
                    excluded_messages=dict(sorted(excluded.items())), count_basis='distinct_conversation',
                    quote_policy='within_one_customer_span', context_policy='context_only_never_product_evidence',
                    redaction=dict(_REDACTION),
                    content_digest=sha256(_canonical(records).encode('utf-8')).hexdigest())
    return records, manifest
