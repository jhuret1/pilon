# Extend PILON with a typed, resumable extractor

Install from this checkout; the distribution is named **pilon-discovery**, and its Python package is `pilon`. These instructions do not imply that this alpha has been published on PyPI.

```sh
pip install -e .
pip install ./examples/pilon-ext-demo
```

The example extension runs offline. It imports the public SDK, lives in a separate package, and recognizes explicit `Label: value` fixtures. It is not a general language model.

## First extraction

```python
from pilon.sdk import ExtractorSpec, FactContract, Signal, load_plugin
from pilon.runtime import LocalRuntime

source = Signal(
    id="description-1", namespace="my-store", source="product-description",
    category="bags", role="catalog", product_id="bag-1",
    text="Laptop size: 16-inch",
)
fact = FactContract(
    key="laptop_size", definition="Laptop size explicitly supported by this bag",
    category="bags", values=("16-inch",), aliases=("Laptop size",),
)
extractor = load_plugin("demo_extractor")()
spec = extractor.spec  # Includes the installed extension's implementation version.

with LocalRuntime("runtime/sdk.sqlite") as runtime:
    result = runtime.run(source, fact, extractor, spec=spec)
    print(result.model_dump(mode="json"))
```

Run it again: the same inputs reuse the verified stored result. A new process can reopen the same database. Runtime completion, result and evidence are committed together; partial successful results are not exposed.

## Evidence is a source contract

| Model | Purpose |
| --- | --- |
| `Signal` | Unchanged source text, namespace, record identity, category, source role and product/variant ownership. |
| `FactContract` | Definition, category, allowed values, aliases and cardinality. An empty value domain is open. |
| `Evidence` | Exact quote, Unicode offsets, document hash and source ownership. |
| `ExtractionResult` | One proposed value and its evidence, or explicit `unknown`/`conflict`. |
| `CandidateFacet` | Demand-side proposal distinguishing attribute, value, coverage and retrieval gaps. |
| `ExecutionFingerprint` | Hash of the inputs that affect one extraction. |

Models are frozen and contain immutable tuples, not mutable nested lists. Unknown fields, unsupported contract versions, nonfinite numbers and ambiguous duplicate JSON keys are rejected by the SDK loaders. Use `from_dict()` or `from_json()` at ingestion boundaries; `model_dump(mode="json")` exports portable JSON data.

Offsets are Python Unicode code-point positions, **`[start, end)`**, in the unchanged source. They are not UTF-8 bytes or JavaScript UTF-16 indices. PILON never normalizes the source before verifying a quote. `Evidence.from_span(source, start, end)` creates a reference; `evidence.verify(source)` checks its identity, hash and exact substring.

`result.verify(source, fact)` additionally checks category, value domain and source role. A demand or external record cannot become a product assertion by itself. `absent` needs an explicit value and citation; absence of mention is `unknown`. A `conflict` contains at least two citations and no assigned value. Cross-source contradictions are resolved or blocked by the existing Extract/Induct aggregation, rather than by this single-source result type.

**An anchored quote is not proof of correct interpretation.** `semantic_status` remains `not_independently_verified`. Accuracy, negation, completeness and recall still require a separately labelled evaluation. The SDK does not award semantic validation from offsets or a passing conformity report.

## Register an extension

Implement the corresponding public protocol: `Connector.read`, `Extractor.extract`, `Normalizer.normalize`, or `Exporter.prepare`/`publish`. These describe interfaces; they do not supply implementations, remote credentials or semantic guarantees.

Register a factory in the extension's own `pyproject.toml`:

```toml
[project.entry-points."pilon.plugins"]
demo_extractor = "pilon_ext_demo:DemoExtractor"
```

`list_plugins()` inspects installed metadata without importing plugins. `load_plugin(name)` explicitly loads one factory, and rejects duplicate entry-point names. Call the returned factory yourself. Plugins are trusted Python code, not sandboxed code. Installing a plugin does not automatically activate it.

## Verify an extension

```python
from pilon.sdk import load_plugin
from pilon.testing import verify_extractor_v1

report = verify_extractor_v1(load_plugin("demo_extractor"))
assert report.passed, report.to_dict()
```

The versioned suite checks the exercised input/output contracts, exact evidence, ownership, Unicode, immutability and repeated calls. You can supply `ExtractorCase` fixtures. It does not infer a semantic score, prove arbitrary future calls correct, or certify every connector/exporter capability. An extractor that returns valid `unknown` results can pass; assess usefulness separately.

## Cache keys and changed inputs

The fingerprint covers raw text, source identity and context, the selected fact's full contract, the extractor's effective specification, and normalization rules. Canonicalization uses sorted JSON keys, explicit finite scalar types and UTF-8. It is a PILON convention, not a claim of full RFC 8785 compatibility. Unicode is not normalized and `true`, `1` and `1.0` remain distinct serialized values.

Put the real implementation version, model revision, prompt and effective parameters in `ExtractorSpec`. A changed remote model hidden behind an unchanged alias cannot be detected automatically. Do not include credentials. `normalization_rules` participates in versioning; it does not automatically execute a normalizer. Your extractor/adapter must apply the rules it declares.

Changing an unrelated fact does not invalidate this extraction. Changing its source, ownership/context, selected contract or declared processing rules requires a new result. Historical results remain inspectable. The runtime observes submitted revisions; it does not monitor a remote catalog for updates or deletions. A connector or scheduler must submit changed records.

## Interruptions and decisions

`PENDING → IN_FLIGHT → SUCCEEDED` is the normal path. Invalid returned contracts become `FAILED`. A provider exception or expired execution lease becomes `UNKNOWN_OUTCOME`: PILON cannot know whether the remote service completed or billed the request.

The default is to stop on an unknown outcome. `on_unknown="skip"` returns `None`; `on_unknown="retry"` explicitly permits another attempt and retains the unresolved attempt in the journal. **Exactly-once remote inference or billing is not guaranteed.** Local result writes are fenced by the live lease. Known failed/cancelled tasks require an explicit `retry(fingerprint)`.

Use `list_tasks()`, `status(fingerprint)` and `recover_expired()` to inspect or recover local state. The runtime uses `sdk_` tables, so it can share an existing PILON SQLite file without replacing the original queue or checkpoints. Schema upgrades are versioned, backed up before migration and refused when the database comes from a newer runtime.

See the [runtime reference](runtime.md) for all methods, lease behavior, decision dependencies and recovery examples.

`record_decision(...)` records an actor (`human`, `agent` or `policy`), action and proof dependencies. Reusing its `decision_id` appends a reversal/review; it never rewrites history. Changed dependencies append a `STALE` event. Recording a decision does not publish product data; publication still uses the reviewed Induct workflow.

## Feed the existing pipeline

```python
from pilon.sdk import LegacyExtractorAdapter
from pilon.loop.extraction import extract

adapter = LegacyExtractorAdapter(extractor, fact, runtime=runtime, spec=spec)
report = extract(candidate, records, model, extractor=adapter, exhaustive=True)
```

Here `candidate`, `records` and `model` use the existing Extract formats; the candidate key must match `fact.key`. The adapter preserves source text and fingerprints additional record metadata as context. It rejects unresolved within-source conflicts, negative assertions without an explicit negative-value mapping, and variant assignments that the existing parent-product projection cannot represent. In particular, `absent("16-inch")` must never become a positive `16-inch` assignment. These results remain available in the SDK runtime. Normal Induct evidence and publication checks still apply.

## Optional integrations

```sh
python -m pip install -e ".[orchestration]"
python -m pip install ./examples/pilon-ext-demo
python examples/prefect_flow.py
```

The Prefect example uses the same local runtime and offline extension. Prefect retries are disabled: an uncertain call must be reconciled explicitly. It needs no LLM credentials. Prefect is optional and is not part of the first-run demo.

For standalone local use, leave `PREFECT_API_URL` **unset**, rather than setting it to an empty string. Prefect can then start its local server. A configured server must have a real URL. The release checker uses an isolated configuration and verifies received events as well as completed flows; it does not change your Prefect profile. See [release acceptance](compatibility.md#upgrade-and-interruption-checks).

`pilon.net` supplies optional bounded HTTP utilities. FastAPI and Typer/Rich provide runtime inspection; they do not replace the existing `pilon` command or workspace. See [compatibility and dependencies](compatibility.md) for installation boundaries and release checks.

After the first extraction above, inspect its durable tasks:

```sh
python -m pip install -e ".[cli]"
pilon-inspect tasks --db runtime/sdk.sqlite
pilon-inspect decisions --db runtime/sdk.sqlite
```

For a local HTTP inspection endpoint, install `python -m pip install -e ".[web]"`, then run:

```python
import uvicorn
from pilon.runtime import LocalRuntime
from pilon.web import create_app

app = create_app(LocalRuntime("runtime/sdk.sqlite"))
uvicorn.run(app, host="127.0.0.1", port=8475)
```

The routes are `GET /health`, `/tasks`, `/tasks/{fingerprint}` and `/decisions`. They inspect the selected database and cannot execute or retry a task. Opening `LocalRuntime` can initialize/migrate its schema. This adapter has no user authentication and is intended for trusted local use on loopback.
