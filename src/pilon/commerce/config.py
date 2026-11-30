"""Validate source configuration without reading credentials or opening a socket."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import re


def _tenant(value, suffix, label):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.' + re.escape(suffix), value):
        raise ValueError(f'{label} must be a tenant hostname ending in {suffix}, without a URL or path.')
    return value


def _env(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', value):
        raise ValueError('Credentials must be environment variable names, never secret values.')
    return value


def validate_config(raw):
    if not isinstance(raw, dict) or raw.get('version') != 1:
        raise ValueError('Commerce configuration requires version 1.')
    if set(raw) - {'version', 'category', 'window_start', 'window_end', 'shopify', 'gorgias'}:
        raise ValueError('Unknown commerce configuration fields; credentials belong in environment variables.')
    out = deepcopy(raw)
    if not isinstance(out.get('category'), str) or not out['category'].strip():
        raise ValueError('Declare one category for this import.')
    for field in ('window_start', 'window_end'):
        try:
            day = date.fromisoformat(out[field])
        except (ValueError, TypeError, KeyError):
            raise ValueError('Set window_start and window_end as YYYY-MM-DD (UTC).') from None
        if day.isoformat() != out[field]:
            raise ValueError('Use YYYY-MM-DD dates.')
    if out['window_start'] > out['window_end']:
        raise ValueError('The observation window must be ordered.')
    shop, chat = out.get('shopify'), out.get('gorgias')
    if not isinstance(shop, dict) or not isinstance(chat, dict):
        raise ValueError('Configure both Shopify and Gorgias sources.')
    if set(shop) - {'shop', 'token_env', 'api_version', 'query', 'max_products'}:
        raise ValueError('Unknown Shopify configuration fields.')
    if set(chat) - {'domain', 'email_env', 'api_key_env', 'view_id', 'max_tickets'}:
        raise ValueError('Unknown Gorgias configuration fields.')
    _tenant(shop.get('shop'), 'myshopify.com', 'Shopify shop')
    _tenant(chat.get('domain'), 'gorgias.com', 'Gorgias account')
    _env(shop.setdefault('token_env', 'SHOPIFY_ACCESS_TOKEN'))
    _env(chat.setdefault('email_env', 'GORGIAS_EMAIL'))
    _env(chat.setdefault('api_key_env', 'GORGIAS_API_KEY'))
    version = shop.setdefault('api_version', '2026-10')
    if not isinstance(version, str) or not re.fullmatch(r'20\d{2}-(01|04|07|10)', version):
        raise ValueError('Pin a Shopify quarterly API version, for example 2026-10.')
    if not isinstance(shop.get('query'), str) or not shop['query'].strip():
        raise ValueError('Supply a Shopify query selecting the declared category; an implicit whole-store import is not supported.')
    if type(chat.get('view_id')) is not int or chat['view_id'] < 1:
        raise ValueError('Select a Gorgias view_id for conversations in the declared category.')
    for source, key, default, maximum in ((shop, 'max_products', 1000, 100000), (chat, 'max_tickets', 100, 10000)):
        n = source.setdefault(key, default)
        if type(n) is not int or not 1 <= n <= maximum:
            raise ValueError(f'{key} must be a positive integer at most {maximum}.')
    return out


def load_config(path):
    try:
        raw = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (ValueError, UnicodeError):
        raise ValueError('Invalid commerce configuration JSON.') from None
    return validate_config(raw)
