"""Offline integration tests using real langchain-core messages and Runnables."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import socket
import subprocess
import sys

import pytest

from pilon.adapters.langchain import documents_to_records, langchain_client_factory
from pilon.model_review import cumulative_report, review_schema, run_benchmark
from pilon.providers import BudgetExceeded, ConfigError, ProviderError


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Network is forbidden in adapter tests')
    monkeypatch.setattr(socket, 'create_connection', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)


@pytest.fixture
def core(monkeypatch):
    pytest.importorskip('langchain_core')
    # LangSmith is optional observability owned by the caller; never activate it
    # in an offline example/test even if the developer's environment enables it.
    monkeypatch.setenv('LANGCHAIN_TRACING_V2', 'false')
    monkeypatch.setenv('LANGSMITH_TRACING', 'false')
    from langchain_core.documents import Document
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.runnables import RunnableLambda
    from pydantic import Field

    class Chat(FakeMessagesListChatModel):
        invocations: int = 0
        bindings: list = Field(default_factory=list)
        seen: list = Field(default_factory=list)
        temperature: float = 0
        throw: bool = False
        bind_error: bool = False

        def bind_tools(self, tools, *, tool_choice=None, **kwargs):
            if self.bind_error:
                raise NotImplementedError('SECRET binding detail')
            return self.bind(tools=tools)

        def with_structured_output(self, schema, *, include_raw=False, **kwargs):
            self.bindings.append((deepcopy(schema), include_raw))
            return super().with_structured_output(schema, include_raw=include_raw, **kwargs)

        def _generate(self, messages, *args, **kwargs):
            self.invocations += 1
            self.seen.append(messages)
            if self.throw:
                raise TimeoutError('SECRET backend response')
            return super()._generate(messages, *args, **kwargs)

    return dict(Chat=Chat, AIMessage=AIMessage, Document=Document, RunnableLambda=RunnableLambda)


def inputs():
    model = dict(category='Tools', synthetic=True, categories=[], facets=[
        dict(key='power', label='Power', values=['corded', 'cordless'])])
    records = [dict(id='q1', role='demand', source='search', category='Tools', text='cordless drill', count=1)]
    config = dict(version=1, provider=dict(kind='ollama', base_url='http://127.0.0.1:11434/v1',
                  model='offline-chat', max_output_tokens=300),
                  limits=dict(max_requests=10, max_input_chars=120000, max_estimated_cost_usd=10,
                              input_price_per_million=1, output_price_per_million=1),
                  benchmark=dict(max_records=20, max_model_chars=60000))
    return model, records, config


def answer(record_id='q1'):
    return dict(record_id=record_id, interpretation='A drill without a cable.', criteria=[
        dict(label='Power', value='cordless', assessment='represented', fact_key='power',
             matched_value='cordless', proposed_key=None, category_refs=[], quote='cordless',
             start=0, end=8, rationale='An exact observed power value.')])


def message(core, response=None, *, arguments=None, usage=False, **kwargs):
    raw = json.dumps(answer() if response is None else response) if arguments is None else arguments
    if usage:
        kwargs.setdefault('usage_metadata', dict(input_tokens=12, output_tokens=8, total_tokens=20))
        kwargs.setdefault('response_metadata', dict(cost_usd=.02))
    return core['AIMessage'](content='', additional_kwargs=dict(tool_calls=[dict(
        id='review', type='function', function=dict(name='pilon_review', arguments=raw))]), **kwargs)


def factory(chat, **kwargs):
    return langchain_client_factory(chat, model_id=kwargs.pop('model_id', 'offline-chat'),
                                    revision=kwargs.pop('revision', 'fixture-v1'), **kwargs)


def run(tmp_path, model, records, config, chat_factory, **kwargs):
    return run_benchmark(model, records, config, output_dir=tmp_path/'out',
                         db=tmp_path/'jobs.sqlite', client_factory=chat_factory, **kwargs)


def test_module_import_is_lazy_even_when_optional_dependency_is_missing():
    code = '''
import importlib.abc
import sys
class NoCore(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(('langchain', 'langsmith')):
            raise ImportError('optional dependency intentionally blocked')
sys.meta_path.insert(0, NoCore())
from pilon.adapters.langchain import langchain_client_factory
assert not any(k.startswith(('langchain', 'langsmith')) for k in sys.modules)
try:
    langchain_client_factory(object(), model_id='model', revision='v1')
except ImportError as exc:
    assert 'pilon-discovery[langchain]' in str(exc)
else:
    raise AssertionError('Missing optional dependency was not reported')
'''
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_dry_run_never_binds_invokes_reads_credentials_or_writes(tmp_path, core, monkeypatch):
    model, records, config = inputs()
    config['provider']['api_key_env'] = 'PILON_MISSING_KEY'
    monkeypatch.delenv('PILON_MISSING_KEY', raising=False)
    chat = core['Chat'](responses=[message(core)])
    make = factory(chat, effective_parameters={'deployment': 'offline'})
    client = make(config)
    assert client.report()['calls'] == 0
    assert client.report()['input_tokens'] is None
    result = run(tmp_path, model, records, config, make)
    assert result['dry_run'] and result['estimates']['estimated_cost_usd'] > 0
    assert result['destination'] == make.identity
    assert chat.invocations == 0 and chat.bindings == []
    assert list(tmp_path.iterdir()) == []


def test_real_structured_output_pipeline_validates_and_replays(tmp_path, core):
    model, records, config = inputs()
    model['facets'][0]['values'].append('last-full-model-value')
    original = deepcopy((model, records, config))
    chat = core['Chat'](responses=[message(core, usage=True)])
    make = factory(chat)
    result = run(tmp_path, model, records, config, make, execute=True)
    assert result['status'] == 'completed' and result['invalid_criteria'] == 0
    assert chat.invocations == 1 and chat.bindings[0][1] is True
    expected_schema = dict(review_schema(model, records[0]), title='pilon_review')
    assert chat.bindings[0][0] == expected_schema
    assert 'last-full-model-value' in chat.seen[0][-1].content
    assert result['inference']['input_tokens'] == 12
    assert result['inference']['output_tokens'] == 8
    assert result['inference']['provider_cost_usd'] == .02
    repeated = run(tmp_path, model, records, config, make, execute=True)
    assert repeated['job_id'] == result['job_id'] and chat.invocations == 1
    assert (model, records, config) == original


@pytest.mark.parametrize('change', ['revision', 'model_id', 'effective', 'temperature'])
def test_changed_identity_rejected_before_completed_checkpoint_reuse(tmp_path, core, change):
    model, records, config = inputs()
    chat = core['Chat'](responses=[message(core)])
    run(tmp_path, model, records, config, factory(chat), execute=True)
    replacement = core['Chat'](responses=[message(core)])
    kwargs = {}
    if change == 'revision':
        kwargs['revision'] = 'fixture-v2'
    elif change == 'model_id':
        kwargs['model_id'] = 'another-deployment'
    elif change == 'effective':
        kwargs['effective_parameters'] = {'custom_reasoning_budget': 100}
    else:
        replacement.temperature = .8
    with pytest.raises(ValueError, match='changed'):
        run(tmp_path, model, records, config, factory(replacement, **kwargs), execute=True)
    assert replacement.invocations == 0 and replacement.bindings == []


def test_identity_detached_order_independent_and_model_mutation_rejected(core):
    chat = core['Chat'](responses=[message(core)])
    params = {'top_p': .9, 'custom': {'a': 1}}
    make = factory(chat, effective_parameters=params)
    same = factory(chat, effective_parameters={'custom': {'a': 1}, 'top_p': .9})
    assert make.identity == same.identity
    params['custom']['a'] = 999
    identity = make.identity
    identity['effective_parameters']['custom']['a'] = 88
    assert make.identity == same.identity
    client = make(inputs()[2])
    chat.temperature = .5
    with pytest.raises(ConfigError, match='settings changed'):
        _ = make.identity
    with pytest.raises(ConfigError, match='settings changed'):
        client.complete_json([dict(role='user', content='x')], schema={'type': 'object'})
    assert chat.invocations == 0


@pytest.mark.parametrize('kwargs', [dict(model_id=''), dict(revision=' '),
                                  dict(effective_parameters={'bad': float('nan')}),
                                  dict(effective_parameters={'bad': (1, 2)}),
                                  dict(effective_parameters={1: 'bad'})])
def test_invalid_identity_is_rejected_offline(core, kwargs):
    chat = core['Chat'](responses=[message(core)])
    with pytest.raises(ConfigError):
        factory(chat, **kwargs)
    assert chat.invocations == 0


@pytest.mark.parametrize('limit', ['requests', 'cost', 'chars'])
def test_local_limits_prevent_binding_and_invocation(core, limit):
    _, _, config = inputs()
    config['limits'][{'requests': 'max_requests', 'cost': 'max_estimated_cost_usd',
                      'chars': 'max_input_chars'}[limit]] = 1 if limit == 'chars' else 0
    chat = core['Chat'](responses=[message(core)])
    client = factory(chat)(config)
    with pytest.raises(BudgetExceeded):
        client.complete_json([dict(role='user', content='request')], schema={'type': 'object'})
    assert chat.invocations == 0 and chat.bindings == []
    assert client.report()['calls'] == client.report()['estimated_cost_usd'] == 0


def test_binding_failure_does_not_count_as_attempt(core):
    chat = core['Chat'](responses=[message(core)], bind_error=True)
    client = factory(chat)(inputs()[2])
    with pytest.raises(ProviderError, match='no invocation') as exc:
        client.complete_json([dict(role='user', content='x')], schema={'type': 'object'})
    assert 'SECRET' not in str(exc.value)
    assert client.report()['calls'] == client.report()['failed_calls'] == 0
    assert client.report()['estimated_cost_usd'] == 0 and chat.invocations == 0


def test_failed_invocation_retains_reservation_and_never_retries(core):
    config = inputs()[2]
    config['limits']['max_requests'] = 1
    chat = core['Chat'](responses=[message(core)], throw=True)
    client = factory(chat)(config)
    with pytest.raises(ProviderError) as exc:
        client.complete_json([dict(role='user', content='x')], schema={'type': 'object'})
    assert 'SECRET' not in str(exc.value)
    report = client.report()
    assert report['calls'] == report['failed_calls'] == chat.invocations == 1
    assert report['estimated_cost_usd'] > 0
    assert report['input_tokens'] is report['output_tokens'] is report['provider_cost_usd'] is None
    with pytest.raises(BudgetExceeded):
        client.complete_json([dict(role='user', content='x')], schema={'type': 'object'})
    assert chat.invocations == 1


@pytest.mark.parametrize('arguments', ['{', '{"x": NaN}', '{"x": Infinity}', '{"x": 1e999}',
                                       '{"x":1,"x":2}', '[]', '```json\n{}\n```'])
def test_real_parser_cannot_hide_invalid_json(core, arguments):
    chat = core['Chat'](responses=[message(core, arguments=arguments)])
    client = factory(chat)(inputs()[2])
    with pytest.raises(ProviderError):
        client.complete_json([dict(role='user', content='x')], schema={'type': 'object'})
    assert client.report()['failed_calls'] == 1 and chat.invocations == 1


@pytest.mark.parametrize('metadata', [dict(finish_reason='length'), dict(stop_reason='max_tokens'),
                                    dict(finish_reason='content_filter'), dict(refusal='SECRET refusal')])
def test_refusal_or_truncation_not_accepted_even_when_json_is_valid(core, metadata):
    chat = core['Chat'](responses=[message(core, response_metadata=metadata)])
    client = factory(chat)(inputs()[2])
    with pytest.raises(ProviderError) as exc:
        client.complete_json([dict(role='user', content='x')], schema={'type': 'object'})
    assert 'SECRET' not in str(exc.value)
    assert client.report()['failed_calls'] == 1


@pytest.mark.parametrize('kind', ['missing_envelope', 'parsing_error', 'nonfinite_parsed',
                                 'raw_mismatch', 'refusal_block', 'truncated_text'])
def test_runnable_envelope_is_not_blindly_trusted(core, kind):
    raw = core['AIMessage'](content='{"x":1}')
    envelope = dict(raw=raw, parsed={'x': 1}, parsing_error=None)
    if kind == 'missing_envelope':
        envelope.pop('raw')
    elif kind == 'parsing_error':
        envelope['parsing_error'] = ValueError('SECRET parser detail')
    elif kind == 'nonfinite_parsed':
        envelope['parsed'] = {'x': float('inf')}
    elif kind == 'raw_mismatch':
        envelope['parsed'] = {'x': 2}
    elif kind == 'refusal_block':
        envelope['raw'] = core['AIMessage'](content=[dict(type='refusal', refusal='SECRET')])
    else:
        envelope['raw'] = core['AIMessage'](content='{"x":1')

    class EnvelopeChat(core['Chat']):
        def with_structured_output(self, schema, *, include_raw=False, **kwargs):
            assert include_raw is True
            return core['RunnableLambda'](lambda _: envelope)

    client = factory(EnvelopeChat(responses=[raw]))(inputs()[2])
    with pytest.raises(ProviderError):
        client.complete_json([dict(role='user', content='x')], schema={'type': 'object'})
    assert client.report()['calls'] == client.report()['failed_calls'] == 1


def test_partial_usage_is_null_and_reservation_accumulates(core):
    chat = core['Chat'](responses=[message(core, usage=True), message(core)])
    client = factory(chat)(inputs()[2])
    messages = [dict(role='user', content='x')]
    estimate = client.estimate_request(messages, schema={'type': 'object'})
    for _ in range(2):
        client.complete_json(messages, schema={'type': 'object'})
    report = client.report()
    assert report['calls'] == 2 and report['usage_reported_calls'] == 1
    assert report['input_tokens'] is report['output_tokens'] is report['provider_cost_usd'] is None
    assert report['known_provider_cost_usd'] == .02
    assert report['estimated_cost_usd'] == pytest.approx(2 * estimate['estimated_cost_usd'])
    assert report['backend_limits_enforced'] is False
    assert cumulative_report([report, report])['input_tokens'] is None
    assert cumulative_report([report, report])['known_provider_cost_usd'] == .04


def test_cost_reservation_blocks_second_call_after_failure(core):
    config = inputs()[2]
    chat = core['Chat'](responses=[message(core)], throw=True)
    make = factory(chat)
    messages, schema = [dict(role='user', content='x')], {'type': 'object'}
    estimate = make(config).estimate_request(messages, schema=schema)
    config['limits']['max_estimated_cost_usd'] = estimate['estimated_cost_usd'] * 1.5
    client = make(config)
    with pytest.raises(ProviderError):
        client.complete_json(messages, schema=schema)
    with pytest.raises(BudgetExceeded, match='cost limit'):
        client.complete_json(messages, schema=schema)
    assert chat.invocations == 1 and client.report()['calls'] == 1


def test_json_text_runnable_path_accepts_zero_reported_usage(core):
    class TextChat(core['Chat']):
        def with_structured_output(self, schema, *, include_raw=False, **kwargs):
            assert include_raw
            raw = core['AIMessage'](content='{"x":1}',
                usage_metadata=dict(input_tokens=0, output_tokens=0, total_tokens=0),
                response_metadata=dict(cost_usd=0, finish_reason='stop'))
            return core['RunnableLambda'](lambda _: dict(raw=raw, parsed={'x': 1}, parsing_error=None))
    client = factory(TextChat(responses=[message(core)]))(inputs()[2])
    assert client.complete_json([dict(role='user', content='x')], schema={'type': 'object'}) == {'x': 1}
    assert client.report()['input_tokens'] == client.report()['provider_cost_usd'] == 0


def test_invalid_evidence_and_unknown_references_use_common_uncertainty(tmp_path, core):
    model, records, config = inputs()
    records[0]['text'] = '🔧 cordless drill'
    response = answer()
    response['criteria'][0].update(start=2, end=10)
    response['criteria'].append(dict(response['criteria'][0], fact_key='invented'))
    response['criteria'].append(dict(response['criteria'][0], quote='fabricated quote'))
    chat = core['Chat'](responses=[message(core, response)])
    result = run(tmp_path, model, records, config, factory(chat), execute=True)
    assert result['invalid_criteria'] == 2
    review = json.loads((tmp_path/'out/reviews.json').read_text(encoding='utf-8'))['reviews'][0]
    assert [c['assessment'] for c in review['criteria']] == ['represented', 'unresolved', 'unresolved']
    for criterion in review['criteria']:
        assert records[0]['text'][criterion['start']:criterion['end']] == criterion['quote']


def test_failed_run_resume_uses_remaining_budget_and_keeps_unknown_usage(tmp_path, core):
    model, records, config = inputs()
    records.append(dict(records[0], id='q2'))
    config['limits']['max_requests'] = 3
    first = core['Chat'](responses=[message(core, usage=True), message(core, arguments='{')])
    with pytest.raises(ValueError, match='checkpointed'):
        run(tmp_path, model, records, config, factory(first), execute=True)
    second = core['Chat'](responses=[message(core, answer('q2'), usage=True)])
    result = run(tmp_path, model, records, config, factory(second), execute=True)
    assert second.invocations == 1 and result['inference']['calls'] == 3
    assert result['inference']['failed_calls'] == 1
    assert result['inference']['input_tokens'] is result['inference']['provider_cost_usd'] is None
    assert result['inference']['known_provider_cost_usd'] == .04


def test_preflight_validates_all_sources_before_model_invocation(tmp_path, core):
    model, records, config = inputs()
    records.append(dict(records[0]))
    chat = core['Chat'](responses=[message(core)])
    with pytest.raises(ValueError, match='Duplicate'):
        run(tmp_path, model, records, config, factory(chat), execute=True)
    assert chat.invocations == 0 and not list(tmp_path.iterdir())


def test_documents_keep_exact_text_occurrences_and_ignore_metadata_claims(core):
    Document = core['Document']
    text = '  🔧 café\r\ncordless drill  '
    docs = [Document(page_content=text, metadata=dict(id=rid, product_id='misleading',
             quote='manufactured', start=0, semantic_review={'claim': 'wrong'}, count=10)) for rid in ['q1', 'q2']]
    records = documents_to_records(docs, category='Tools', role='demand', source='search')
    assert [r['id'] for r in records] == ['q1', 'q2']
    assert all(r == dict(id=rid, role='demand', source='search', category='Tools', text=text, count=1)
               for r, rid in zip(records, ['q1', 'q2']))
    assert records[0]['text'][2:3] == '🔧'
    catalog = documents_to_records([Document(page_content=text, metadata={'sid': 'asset1', 'pid': 'sku1'})],
                                  category='Tools', role='catalog', source='pim', id_key='sid', product_id_key='pid')
    assert catalog[0]['product_id'] == 'sku1' and catalog[0]['text'] == text
    assert 'count' not in catalog[0]


@pytest.mark.parametrize('kind', ['missing_id', 'duplicate_id', 'missing_product_id', 'empty_text', 'bad_role'])
def test_documents_require_source_and_product_identity(core, kind):
    Document = core['Document']
    docs = [Document(id='not-a-source-id', page_content='original', metadata={'id': 'one'})]
    role = 'demand'
    if kind == 'missing_id':
        docs[0].metadata.clear()
    elif kind == 'duplicate_id':
        docs.append(docs[0])
    elif kind == 'missing_product_id':
        role = 'catalog'
    elif kind == 'empty_text':
        docs[0].page_content = ' '
    else:
        role = 'mixed'
    with pytest.raises(ConfigError):
        documents_to_records(docs, category='Tools', role=role, source='source')


def test_transport_is_rejected_instead_of_silently_ignored(core):
    make = factory(core['Chat'](responses=[message(core)]))
    with pytest.raises(ConfigError, match='transport'):
        make(inputs()[2], transport=lambda *args: pytest.fail('must not call transport'))


def test_offline_demo_has_present_gap_and_unresolved(tmp_path, core):
    demo = Path(__file__).resolve().parents[2] / 'examples/langchain/offline_demo.py'
    namespace = runpy.run_path(str(demo))
    result = namespace['run_demo'](tmp_path)
    assert result['status'] == 'completed' and result['completed_reviews'] == 4
    reviews = json.loads((tmp_path/'reviews.json').read_text(encoding='utf-8'))['reviews']
    states = {c['assessment'] for r in reviews for c in r['criteria']}
    assert {'represented', 'value_gap', 'attribute_gap', 'unresolved'} == states
