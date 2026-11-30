"""Optional, synchronous LangChain bridge to ``model_review.run_benchmark``.

Bring an already configured BaseChatModel; no model is loaded from configuration.
Only ``complete_json`` binds structured output and invokes the model. The factory's
JSON ``identity`` must be fingerprinted by the common runner BEFORE checkpoint
lookup. See examples/langchain/README.md for configuration and backend limitations.
"""
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
import time

from ..providers import (
    BudgetExceeded, Client, ConfigError, ProviderError, _MAX_RESPONSE_BYTES, _json_loads,
)


def _core():
    try:
        from langchain_core.language_models.chat_models import BaseChatModel
        from langchain_core.messages import AIMessage
    except ImportError:
        raise ImportError('Install pilon-discovery[langchain] to use this adapter.') from None
    return BaseChatModel, AIMessage


def _json_text(value):
    # json.dumps otherwise silently accepts tuples and coerces non-string keys.
    def check(item):
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError('JSON object keys must be strings.')
            for child in item.values():
                check(child)
        elif type(item) is list:
            for child in item:
                check(child)
        elif item is not None and type(item) not in (str, bool, int, float):
            raise ValueError('Only JSON values are supported.')
    check(value)
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    text.encode('utf-8')
    return text


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(label + ' must be nonempty text.')
    return value


# These public fields supplement the provider's own identifying parameters. No
# credentials, callbacks, caches, tags, or runtime counters are introspected.
_SETTING_FIELDS = (
    'model', 'model_name', 'temperature', 'top_p', 'top_k', 'max_tokens',
    'max_output_tokens', 'max_completion_tokens', 'seed', 'stop', 'stop_sequences',
    'frequency_penalty', 'presence_penalty', 'reasoning_effort', 'reasoning',
    'thinking', 'model_kwargs', 'extra_body', 'disabled_params', 'streaming',
    'max_retries', 'timeout', 'request_timeout',
)


def _settings_hash(chat_model):
    try:
        settings = dict(identifying_parameters=chat_model._identifying_params,
                        public_parameters={name: getattr(chat_model, name)
                                           for name in _SETTING_FIELDS if hasattr(chat_model, name)})
        return sha256(_json_text(settings).encode('utf-8')).hexdigest()
    except Exception:
        raise ConfigError('Model identifying parameters must be finite JSON; expose stable JSON settings in the model wrapper.') from None


class _Factory:
    def __init__(self, chat_model, model_id, revision, effective_parameters):
        BaseChatModel, _ = _core()
        if not isinstance(chat_model, BaseChatModel):
            raise ConfigError('chat_model must be an already configured BaseChatModel.')
        self._model = chat_model
        parameters = {} if effective_parameters is None else effective_parameters
        if type(parameters) is not dict:
            raise ConfigError('effective_parameters must be a finite JSON object.')
        try:
            parameters = _json_loads(_json_text(parameters))
        except (ValueError, TypeError, RecursionError):
            raise ConfigError('effective_parameters must be a finite JSON object without secrets.') from None
        self._identity = dict(adapter='langchain', contract_version=1,
                              model_id=_text(model_id, 'model_id'), revision=_text(revision, 'revision'),
                              effective_parameters=parameters, model_settings_sha256=_settings_hash(chat_model))

    def _check_settings(self):
        if _settings_hash(self._model) != self._identity['model_settings_sha256']:
            raise ConfigError('Chat model settings changed; build a new factory and use a new output directory.')

    @property
    def identity(self):
        """Detached JSON identity; access also rejects detectable model mutation."""
        self._check_settings()
        return deepcopy(self._identity)

    def __call__(self, config, transport=None):
        self._check_settings()
        return _LangChainClient(config, self, transport=transport)


def langchain_client_factory(chat_model, *, model_id, revision, effective_parameters=None):
    """Return ``factory(config, transport=None)`` for the shared benchmark runner.

    ``model_id`` and ``revision`` are required stable operator assertions, never
    inferred from a class name. ``effective_parameters`` declares provider settings
    omitted from the model's identifying/public parameters (including deployment
    identity and custom wrappers). It is recorded verbatim: never include secrets.
    Parameters are identity metadata, NOT kwargs applied to the supplied model.
    Recreate the factory after changing any model settings or backend revision.
    """
    return _Factory(chat_model, model_id, revision, effective_parameters)


def _structured_object(envelope, AIMessage):
    if not isinstance(envelope, dict) or not {'raw', 'parsed', 'parsing_error'} <= envelope.keys():
        raise ProviderError('Structured output must include raw, parsed and parsing_error.')
    if envelope['parsing_error'] is not None:
        raise ProviderError('Structured output parsing failed.')
    raw, parsed = envelope['raw'], envelope['parsed']
    if not isinstance(raw, AIMessage) or raw.invalid_tool_calls or len(raw.tool_calls) > 1:
        raise ProviderError('Structured output did not contain a valid AIMessage.')
    for metadata in (raw.additional_kwargs, raw.response_metadata):
        if metadata.get('refusal') or metadata.get('error') or metadata.get('blocked'):
            raise ProviderError('Model refused or blocked the completion.')
        for field in ('finish_reason', 'stop_reason'):
            reason = metadata.get(field)
            if reason is not None and reason not in ('stop', 'tool_calls', 'function_call', 'end_turn', 'tool_use', 'STOP'):
                raise ProviderError('Model completion was truncated, refused or incomplete.')
    blocks = raw.content if isinstance(raw.content, list) else []
    if any(isinstance(block, dict) and block.get('type') in ('refusal', 'error') for block in blocks):
        raise ProviderError('Model refused the completion.')
    if type(parsed) is not dict:
        raise ProviderError('Parsed completion must be a JSON object.')
    try:
        parsed_text = _json_text(parsed)
        if len(parsed_text.encode('utf-8')) > _MAX_RESPONSE_BYTES:
            raise ValueError('Structured response exceeds the local size limit.')
        # Check original argument strings too: some LangChain parsers accept NaN,
        # duplicate keys, fences, or repair truncated JSON. Do not trust repairs.
        wire_calls = raw.additional_kwargs.get('tool_calls')
        legacy = raw.additional_kwargs.get('function_call')
        if wire_calls is not None:
            if not isinstance(wire_calls, list) or len(wire_calls) != 1:
                raise ValueError('Expected exactly one structured tool call.')
            candidate = _json_loads(wire_calls[0]['function']['arguments'])
        elif legacy is not None:
            candidate = _json_loads(legacy['arguments'])
        elif raw.tool_calls:
            if len(raw.tool_calls) != 1:
                raise ValueError('Expected exactly one structured tool call.')
            candidate = raw.tool_calls[0]['args']
        else:
            content = raw.content
            if isinstance(content, list):
                content = ''.join(block if isinstance(block, str) else block.get('text', '')
                                  for block in content if isinstance(block, str)
                                  or (isinstance(block, dict) and block.get('type') == 'text'))
            candidate = _json_loads(content)
        if type(candidate) is not dict or _json_text(candidate) != parsed_text:
            raise ValueError('Raw and parsed output disagree.')
        return _json_loads(parsed_text)
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise ProviderError('Completion must be strict finite JSON matching the raw response.') from None


class _LangChainClient(Client):
    """Client-compatible local reservations; no implied backend enforcement."""
    def __init__(self, config, factory, transport=None):
        if transport is not None:
            raise ConfigError('LangChain uses the supplied chat model; transport is unsupported.')
        super().__init__(config)
        self._factory = factory
        if self._config['provider']['model'] != factory.identity['model_id']:
            raise ConfigError('provider.model must match the factory model_id.')

    def _body(self, messages, schema):
        # LangChain's generic JSON-schema-to-tool conversion requires a title.
        # Include that addition in the reservation as well as the actual binding.
        if isinstance(schema, dict):
            schema = dict(schema)
            schema.setdefault('title', 'pilon_review')
        body = _json_loads(super()._body(messages, schema).decode('utf-8'))
        # Budget the actual adapter inputs: messages AND the independently bound
        # schema. A schema embedded in an instruction is still bound separately.
        data = _json_text(dict(messages=body['messages'], schema=schema)).encode('utf-8')
        if len(data.decode('utf-8')) > self._config['limits']['max_input_chars']:
            raise BudgetExceeded('Request exceeds max_input_chars, including instructions and bound schema.')
        return data

    def estimate_request(self, messages, schema=None):
        self._factory._check_settings()
        if schema is None:
            raise ProviderError('Structured output requires a JSON object schema.')
        return super().estimate_request(messages, schema=schema)

    def complete_json(self, messages, schema=None):
        with self._lock:
            self._factory._check_settings()
            if schema is None:
                raise ProviderError('Structured output requires a JSON object schema.')
            data = self._body(messages, schema)
            estimate = self._estimated_cost(data)
            limits = self._config['limits']
            if self._calls >= limits['max_requests']:
                raise BudgetExceeded('Request limit reached.')
            if self._estimate + estimate > Decimal(str(limits['max_estimated_cost_usd'])):
                raise BudgetExceeded('Estimated cost limit would be exceeded; this is not a billing cap.')
            _, AIMessage = _core()
            try:
                binding_schema = deepcopy(schema)
                binding_schema.setdefault('title', 'pilon_review')
                runnable = self._factory._model.with_structured_output(binding_schema, include_raw=True)
                if not callable(getattr(runnable, 'invoke', None)):
                    raise TypeError('Expected an invokable Runnable.')
            except Exception:
                raise ProviderError('Model cannot bind structured output; no invocation was attempted.') from None
            self._factory._check_settings()
            self._estimate += estimate
            started = time.perf_counter()
            try:
                envelope = runnable.invoke(_json_loads(data.decode('utf-8'))['messages'])
                raw = envelope.get('raw') if isinstance(envelope, dict) else None
                if isinstance(raw, AIMessage):
                    self._record_usage(raw)
                return _structured_object(envelope, AIMessage)
            except BaseException as exc:
                self._failed += 1
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    raise
                raise ProviderError('LangChain invocation or structured output failed; the adapter did not retry.') from None
            finally:
                # Binding failures and budget rejections do not count as attempts;
                # thrown invocations and invalid/refused outputs do, retaining cost.
                self._calls += 1
                self._elapsed += time.perf_counter() - started

    def _record_usage(self, raw):
        usage = raw.usage_metadata or {}
        metadata = raw.response_metadata
        provider_usage = metadata.get('token_usage', metadata.get('usage', {}))
        if not isinstance(provider_usage, dict):
            provider_usage = {}
        self._usage(dict(prompt_tokens=usage.get('input_tokens', provider_usage.get('prompt_tokens')),
                         completion_tokens=usage.get('output_tokens', provider_usage.get('completion_tokens')),
                         cost=metadata.get('cost_usd', provider_usage.get('cost'))))

    def report(self):
        with self._lock:
            report = super().report()
            complete = self._calls > 0 and self._token_calls == self._calls
            report.update(provider='langchain', model=self._factory._identity['model_id'],
                          input_tokens=self._input_tokens if complete else None,
                          output_tokens=self._output_tokens if complete else None,
                          cost_basis=('Local UTF-8 request bytes plus configured output reservation at declared prices. '
                                      'Backend framing, token caps, timeouts and internal retries are not enforced; '
                                      'this is not a billing cap.'),
                          adapter_retries=0, backend_limits_enforced=False)
            return report


def documents_to_records(documents, *, category, role, source, id_key='id', product_id_key='product_id'):
    """Convert Documents without rewriting page_content or inventing evidence.

    IDs must be explicit, nonempty strings in metadata. Duplicate IDs are errors;
    duplicate text with distinct IDs remains distinct occurrences. Catalog records
    require explicit product IDs; demand records never inherit product identities.
    Only provenance IDs are read from metadata; claims, quotes and spans are ignored.
    Offsets subsequently refer to Python characters in the unchanged page_content.
    """
    _core()
    from langchain_core.documents import Document
    for value, label in ((category, 'category'), (source, 'source'), (id_key, 'id_key'),
                         (product_id_key, 'product_id_key')):
        _text(value, label)
    if role not in ('demand', 'catalog'):
        raise ConfigError('role must be demand or catalog; convert each source role separately.')
    records, seen = [], set()
    for document in documents:
        if not isinstance(document, Document):
            raise ConfigError('documents must contain LangChain Documents.')
        rid = _text(document.metadata.get(id_key), 'metadata source ID')
        if rid in seen:
            raise ConfigError('Duplicate metadata source ID; supply distinct occurrence IDs, never deduplicate by text.')
        seen.add(rid)
        text = _text(document.page_content, 'page_content')
        record = dict(id=rid, category=category, role=role, source=source, text=text)
        if role == 'catalog':
            record['product_id'] = _text(document.metadata.get(product_id_key), 'metadata product ID')
        else:
            record['count'] = 1
        records.append(record)
    return records
