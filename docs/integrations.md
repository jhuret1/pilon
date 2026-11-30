# Try PILON with your existing stack

**First time here? [Clone → install → test both adapters](adapter-quickstart.md)**
with fictional products and no API key. The guide below connects your own systems.

Start with **Benchmark**: compare customer requests with the attributes and values
your application already knows. It outputs covered criteria, proposed additions
and unresolved requests, with exact quotations. It does not publish changes.

| You already have | Use | What remains your responsibility |
| --- | --- | --- |
| A Meilisearch product index | Read-only index adapter and `benchmark index` | A read-capable API key, selected fields, bounded source scope and customer requests |
| LangChain documents and a configured chat model | `documents_to_records` and `langchain_client_factory` | Provider installation, backend timeouts/retries, identity and price estimates |
| An OpenAI-compatible API, OpenRouter or Ollama | Existing declarative model configs | Model service, credentials, inference quality and current prices |
| Shopify + Gorgias | [Commerce workflow](shopify-gorgias.md) | Account access and an explicit catalog/conversation scope |
| Another framework | [SDK protocols and plugin kit](sdk.md) | Its adapter and destination-specific behavior |

Algolia and Qdrant adapters are not included in this release. Neither is needed to
try the two integrations below.

## Meilisearch: inspect the index you already serve

Install from the checkout with `python -m pip install -e .`. No Meilisearch Python
SDK is required. Copy [benchmark-meilisearch.json](../configs/benchmark-meilisearch.json)
and edit the index URL, index name, fields, request file and inference configuration.
Paths in the file are relative to that file, not your working directory.

Requests can be a plain UTF-8 CSV:

```csv
id,query
q1,cordless drill
q2,solar powered drill
q3,something for the weekend
```

Choose `id_column` and `text_column` in the configuration. IDs must be unique;
text is preserved exactly. These are customer requests, not reviews inferred to
be requests. The example uses a local Ollama configuration; edit
`inference_config` to use your existing hosted provider instead.

```sh
# Validate locally: no source read or inference.
pilon benchmark index --config configs/benchmark-meilisearch.json

# Read the index and preview inference limits. No model invocation.
pilon benchmark index --config configs/benchmark-meilisearch.json --fetch

# Explicitly enable the configured model against that saved snapshot.
pilon benchmark index --config configs/benchmark-meilisearch.json --execute
```

Supply `MEILI_API_KEY` in your environment when the source config uses that name.
Use a key restricted to reading the index, settings and documents. Model
credentials belong to the separate inference config. Source/API errors do not
echo response bodies or keys.

Open `runtime/meilisearch-benchmark/benchmark/report.html`. The same directory has
`report.json`, `report.csv`, the validated decisions and usage checkpoint. Repeating
the command reuses validated reviews. To read a newer index or change model
settings, use a **new output directory**. PILON never overwrites a frozen snapshot.

**Scope matters:** selected fields and bounded documents yield observed values.
A missing value means “not observed in this snapshot,” not “the store has no such
product.” Filterable index settings are shown separately; they do not prove which
filters are visible in the storefront. JSON types and null/missing distinctions
are retained in source observations. The adapter checks for changes during the
read, but Meilisearch pagination does not provide an atomic transaction snapshot.

For a reproducible local service fixture, see the
[Meilisearch example](../examples/meilisearch/README.md).

## LangChain: keep your existing model

```sh
python -m pip install -e '.[langchain]'
```

Pass your already configured `BaseChatModel` to the adapter; install your chosen
LangChain provider separately. No global provider is selected for you.

```python
from pilon.adapters.langchain import documents_to_records, langchain_client_factory
from pilon.model_review import run_benchmark
from pilon.providers import load_config
from pilon.benchmarking import export_review_report

# chat_model and documents come from your existing application.
config = load_config("configs/local-ollama.json")  # edit to match your backend first
records = documents_to_records(
    documents, category="Tools", role="demand", source="site_search"
)
factory = langchain_client_factory(
    chat_model, model_id=config["provider"]["model"], revision="2026-11-30",
    effective_parameters={"temperature": 0},
)
result = run_benchmark(
    catalog_model, records, config,
    output_dir="runtime/langchain-run", db="runtime/langchain.sqlite",
    client_factory=factory, execute=False,
)
```

Use an inference config with limits and prices matching your actual backend;
the supplied LangChain model makes the call. `effective_parameters` is identity
metadata, not a way to configure the model. Never include secrets. `execute=False`
does not invoke the model. After reviewing the preview, set `execute=True` and call
`export_review_report("runtime/langchain-run")` for portable outputs.

Documents require stable `metadata["id"]`; catalog records also require a product
ID. The adapter preserves `page_content`, never turns metadata into a quote, and
never treats catalog text as a customer request. `with_structured_output` must be
supported by your chat model. Invalid quotes and references become unresolved;
malformed or refused completions fail safely.

PILON bounds its own calls and estimated reservations. Configure retries, timeout,
output token limit, tracing and caching on the supplied backend as well. A wrapper
that retries internally can make more provider requests than PILON invocations.
Unreported usage remains unknown; an estimate is not an invoice.

The [offline LangChain example](../examples/langchain/README.md) uses real LangChain
interfaces with synthetic responses. It tests wiring and evidence validation,
**not** model accuracy and costs no inference credits.
