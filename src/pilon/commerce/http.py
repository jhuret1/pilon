"""Bounded JSON transport for tenant-specific, read-only source adapters."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import random
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ConnectorError(ValueError):
    """Safe to display: never contains response bodies or credentials."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ConnectorError('Source redirected the request; credentials were not forwarded.')


def _retry_after(value):
    if not value:
        return None
    try:
        return max(0, float(value))
    except (ValueError, TypeError):
        try:
            return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None


def request_json(method, url, *, headers=None, json_body=None, attempts=3,
                 timeout=30, max_bytes=20_000_000, opener=None, sleep=time.sleep):
    """No redirects, bounded retries/response size and sanitized failure messages.

    Long Retry-After values abort instead of sleeping indefinitely or retrying early.
    POST is used by Shopify's read-only GraphQL queries, never by a mutation here.
    """
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.username or parts.password or parts.fragment
            or parts.port not in (None, 443) or not parts.hostname
            or not parts.hostname.endswith(('.myshopify.com', '.gorgias.com'))):
        raise ConnectorError('Commerce requests require an HTTPS Shopify or Gorgias tenant URL.')
    if method not in ('GET', 'POST') or not 1 <= attempts <= 5 or not 0 < timeout <= 60:
        raise ConnectorError('Invalid source request bounds.')
    payload = None if json_body is None else json.dumps(json_body, ensure_ascii=False, allow_nan=False).encode()
    safe_headers = {'Accept': 'application/json', **(headers or {})}
    if payload is not None:
        safe_headers['Content-Type'] = 'application/json'
    request = Request(url, data=payload, headers=safe_headers, method=method)
    client = opener or build_opener(_NoRedirect())
    for attempt in range(attempts):
        delay = None
        try:
            with client.open(request, timeout=timeout) as response:
                data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ConnectorError('Source response exceeded the size limit; no snapshot was published.')
            try:
                result = json.loads(data)
            except (ValueError, UnicodeError):
                raise ConnectorError('Source returned invalid JSON; no snapshot was published.') from None
            if not isinstance(result, (dict, list)):
                raise ConnectorError('Source returned an unexpected JSON shape.')
            return result
        except HTTPError as error:
            status = error.code
            delay = _retry_after(error.headers.get('Retry-After'))
            error.close()
            if status not in (429, 500, 502, 503, 504):
                raise ConnectorError(f'Source HTTP {status}; check account access and configuration.') from None
            if attempt == attempts - 1:
                raise ConnectorError(f'Source HTTP {status} after {attempts} attempts; retry the import later.') from None
        except (URLError, TimeoutError, ConnectionError, OSError):
            if attempt == attempts - 1:
                raise ConnectorError('Source network request failed; no snapshot was published.') from None
        if delay is not None and (delay > 30 or not 0 <= delay <= 30):
            raise ConnectorError('Source requested a longer rate-limit pause; retry the import later.')
        sleep(delay if delay is not None else min(8, 2 ** attempt + random.random()))
    raise ConnectorError('Source import did not complete.')
