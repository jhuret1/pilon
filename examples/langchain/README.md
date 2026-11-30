# LangChain adapter

For platform-specific clone/install commands and expected results, start with the
[adapter quickstart](../../docs/adapter-quickstart.md).

Install the optional dependency, then run the offline demo from the repository root:

```console
python -m pip install -e ".[langchain]"
python examples/langchain/offline_demo.py --output-dir runtime/langchain-demo
```

This uses LangChain's official `FakeMessagesListChatModel`, real Runnable tool
parsing, and PILON's existing semantic validation and benchmark runner. Four
synthetic queries produce a represented criterion, an unobserved value, a proposed
attribute and an unresolved identity. `reviews.json`, `benchmark.json`, and
`report.html` / `.csv` / `.json` are written beside the durable checkpoint. Opening
`report.html` shows the validated result. Canned decisions demonstrate integration,
not model accuracy. The four recorded invocations are local fake calls; there are
no API calls. Unreported actual costs and tokens remain `null`, including here.
Repeating the command reuses the completed checkpoint without invoking the fake.

## Bring your own configured model

```python
from pilon.adapters.langchain import langchain_client_factory
from pilon.model_review import run_benchmark

# chat_model is an ALREADY configured BaseChatModel supporting structured output.
# Configure provider credentials, output caps, timeouts and max_retries=0 there.
factory = langchain_client_factory(
    chat_model,
    model_id="your-stable-deployment-id",
    revision="your-immutable-model-and-wrapper-revision",
    effective_parameters={"temperature": 0, "max_tokens": 500, "max_retries": 0},
)
summary = run_benchmark(
    model, records, config, output_dir="review-output", db="review-jobs.sqlite",
    execute=False, client_factory=factory,
)
# Review the offline plan, then explicitly use execute=True for invocation.
```

The public signatures are:

```python
langchain_client_factory(chat_model, *, model_id, revision, effective_parameters=None)
factory(config, transport=None)
documents_to_records(documents, *, category, role, source, id_key="id", product_id_key="product_id")
```

Use the existing version 1 `providers.load_config` format (a complete example is
in `offline_demo.py`). `provider.model` must equal `model_id`. The legacy provider
kind, URL and credential environment reference are validated for compatibility;
the adapter does not use them to connect or select a model. No class names or
imports are resolved from configuration. `transport` must be `None`.

`factory.identity` is a detached JSON object containing `adapter="langchain"`,
`contract_version=1`, `model_id`, `revision`, `effective_parameters`, and
`model_settings_sha256`. The common runner fingerprints it **before checkpoint
lookup**, so model/revision/parameter changes cannot reuse earlier reviews. The
hash covers the model's declared `_identifying_params` plus public generation
settings such as temperature, output limits, seed, model kwargs and retry options.
These settings must be finite JSON. Detectable mutations after factory creation
are rejected, even before a dry run. Construct a new factory and choose a new
output directory after changing the model.

`effective_parameters` supplements identity with settings the model does not expose:
custom wrappers, deployment/routing identity, cache policy, or hidden generation
settings. Its default `{}` is appropriate only when the model exposes every
relevant setting. It does **not** configure the model. The caller must declare all
remaining effective settings, keep the deployment revision immutable, and avoid
mutating the model or wrapper during a run. Do not put credentials in this mapping:
it is persisted verbatim. Opaque non-JSON model settings require a model wrapper
that exposes a stable JSON identity. Credential fields are not introspected.

Construction and estimation do not bind structured output, invoke the model, read
environment credentials, or write files. At execution, the adapter passes the
shared `review_schema` to `with_structured_output(..., include_raw=True)` (adding
the JSON Schema title `pilon_review` required for generic tool conversion).
LangChain returns `raw`, `parsed`, and `parsing_error`; this shape and the absence
of automatic validation for dictionary schemas are documented in the
[official structured output reference](https://reference.langchain.com/python/langchain-core/language_models/chat_models/BaseChatModel/with_structured_output).
PILON checks both parsed values and available raw JSON/tool arguments. Malformed
JSON, duplicate keys, nonfinite numbers, parser errors, refusals, known truncation
signals, multiple tool calls, and disagreement with raw output fail the attempt.
Exact quotations, offsets, known attributes/values and uncertainty handling remain
the shared runner's responsibility: unsupported claims become `unresolved`.

## Limits and accounting

PILON enforces local invocation count, serialized input size, and a cumulative
estimated-cost reservation before each call. Every attempted invocation keeps its
reservation, including exceptions and invalid output; binding failures consume
neither calls nor reservations. The common runner retains reservations on resume.
The estimate includes JSON instructions and schema, UTF-8 bytes as a token proxy,
and the configured output reservation. All pending requests are checked before
execution. These are local estimates, **not a billing cap**.

The adapter never applies `provider.temperature`, `provider.max_output_tokens` or
`provider.timeout_seconds` to your chat model. Set those on the model itself and
declare their effective values in its identity. The configured output cap is only
a reservation allowance. Provider tool framing, tokenizer behavior, backend
retries, output caps, deadlines, and provider limits cannot be enforced by this
bridge. It adds no retries and does not prove that the configured backend has
disabled its own retries. Configure retries/timeouts explicitly on the supplied
model. Callbacks, tracing, caching and rate limiters also belong to the caller;
the offline demo explicitly disables environment-enabled tracing.

Token usage comes from `AIMessage.usage_metadata`, falling back to provider
`response_metadata.token_usage` / `.usage` prompt and completion tokens. Actual
USD cost is recorded only from explicit `response_metadata.cost_usd` or provider
usage `cost` (which must be USD). Totals are `null` unless all attempted calls
reported that measure. `known_provider_cost_usd` preserves partial known cost;
completeness counters distinguish reported usage from missing data. No monetary
cost is inferred from token counts. Reports contain no prompts or raw responses.

## Converting Documents

```python
from langchain_core.documents import Document
from pilon.adapters.langchain import documents_to_records

demands = documents_to_records(
    [Document(page_content="  🔧 cordless drill\n", metadata={"id": "search-event-17"})],
    category="Tools", role="demand", source="search_events",
)
catalog = documents_to_records(
    [Document(page_content="Power: cordless", metadata={"id": "pim-row-8", "product_id": "sku-4"})],
    category="Tools", role="catalog", source="pim",
)
```

`page_content` is copied exactly, including whitespace, Unicode and line endings.
Evidence offsets are Python character indices into that unchanged string, not
bytes, tokens, or the pre-split parent document. Supply stable, nonempty string
source IDs in metadata (customize `id_key` as needed). `Document.id` is not a
fallback. Distinct occurrences with identical text require distinct source IDs
and remain separate; duplicate IDs raise an error instead of being hashed,
renumbered or silently deduplicated. Each demand counts once; aggregate upstream
only when that matches your intended demand unit.

Convert demand and catalog sources separately. Catalog rows require an explicit
metadata product ID (`product_id_key`); demand rows never inherit product IDs.
Only IDs are consumed from metadata: metadata claims, quotes, spans, counts and
previous reviews do not become exact source evidence. Text must be nonempty.
This converter does not build a catalog schema: supply your separately validated
full model/snapshot to `run_benchmark`, and pass only the demand records for review.
