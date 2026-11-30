"""Four canned reviews through real LangChain parsing and PILON validation.

Run from the repository root:
    python examples/langchain/offline_demo.py --output-dir /tmp/pilon-langchain
No API key, network call, or inference is needed. Decisions are synthetic fixtures,
not a test of a model's accuracy. See README.md for a configured real chat model.
"""
import argparse
import json
import os
from pathlib import Path
import sys

try:
    from langchain_core.documents import Document
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
except ModuleNotFoundError:
    sys.exit('Install the example dependency first: python -m pip install -e ".[langchain]" (from the repository root).')

from pilon.adapters.langchain import documents_to_records, langchain_client_factory
from pilon.benchmarking import export_review_report
from pilon.model_review import run_benchmark


class OfflineReviewChat(FakeMessagesListChatModel):
    """Use the official fake chat with BaseChatModel's real structured parser.

    The fake supplies canned AI tool messages. This small binding shim only allows
    LangChain to attach the tool schema; it does not implement a second parser.
    """
    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return self.bind(tools=tools)


def run_demo(output_dir):
    # Explicitly disable optional tracing for this offline-only example.
    previous = {key: os.environ.get(key) for key in ('LANGCHAIN_TRACING_V2', 'LANGSMITH_TRACING')}
    try:
        for key in previous:
            os.environ[key] = 'false'
        return _run_demo(Path(output_dir))
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _run_demo(root):
    model = dict(category='Tools', synthetic=True, categories=[], facets=[
        dict(key='power', label='Power', values=['corded', 'cordless'])])
    documents = [Document(page_content=text, metadata={'id': rid}) for rid, text in [
        ('q1', 'cordless drill'), ('q2', 'solar drill'),
        ('q3', 'repairable drill'), ('q4', 'Does model 42 fit?')]]
    records = documents_to_records(documents, category='Tools', role='demand', source='synthetic_queries')
    decisions = [
        ('represented', 'Power', 'cordless', 'power', 'cordless', None,
         'Cordless is an observed value in the supplied model.'),
        ('value_gap', 'Power', 'solar', 'power', None, None,
         'Solar is not observed in the supplied power values; this does not prove product unavailability.'),
        ('attribute_gap', 'Repairability', 'repairable', None, None, 'repairability',
         'The supplied schema has no repairability field; this is a proposal for review.'),
        ('unresolved', 'Product identity', None, None, None, None,
         'Model 42 and the intended fit target have no unique identity in the supplied evidence.'),
    ]
    responses = []
    for record, (state, label, value, key, matched, proposed, reason) in zip(records, decisions):
        criterion = dict(label=label, value=value, assessment=state, fact_key=key,
                         matched_value=matched, proposed_key=proposed, category_refs=[],
                         quote=record['text'], start=0, end=len(record['text']), rationale=reason)
        review = dict(record_id=record['id'], interpretation=reason, criteria=[criterion])
        responses.append(AIMessage(content='', additional_kwargs={'tool_calls': [dict(
            id=record['id'], type='function', function=dict(name='pilon_review', arguments=json.dumps(review)))]}))
    chat = OfflineReviewChat(responses=responses, cache=False)
    make = langchain_client_factory(chat, model_id='offline-review-fixture', revision='v1',
                                    effective_parameters={'fixture': 'four-canned-tool-messages', 'cache': False})
    # Version 1 config is reused by the common runner. base_url/kind are legacy
    # config fields only: this adapter never sends HTTP or loads credentials.
    config = dict(version=1, provider=dict(kind='ollama', base_url='http://127.0.0.1:11434/v1',
                  model='offline-review-fixture', max_output_tokens=500),
                  limits=dict(max_requests=4, max_input_chars=120000, max_estimated_cost_usd=1,
                              input_price_per_million=1, output_price_per_million=1),
                  benchmark=dict(max_records=4, max_model_chars=60000))
    result = run_benchmark(model, records, config, output_dir=root, db=root/'jobs.sqlite',
                           execute=True, client_factory=make)
    result['reports'] = export_review_report(root, source_manifest=dict(
        kind='synthetic_langchain_fixture', requests=4, model_revision='v1', api_calls=0))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run_demo(args.output_dir), indent=2, allow_nan=False))
