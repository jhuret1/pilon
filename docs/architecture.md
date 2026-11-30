# Repository architecture

PILON compares customer requests with an existing model, then grounds selected
changes in product sources. Integrations supply inputs or inference; the shared
runner retains responsibility for quote checks, decisions and resume.

```text
src/pilon/
  sdk.py, contracts.py, protocols.py   Public extension contracts
  runtime.py, plugins.py              Durable extraction and plugin discovery
  adapters/                          Optional service/framework integrations
    meilisearch.py                   Read-only index observations
    langchain.py                     Documents and an existing chat model
  benchmarking/                      Index workflow and portable reports
  model_review.py, providers.py       Semantic review, validation and budgets
  commerce/                          Shopify + Gorgias source workflows
  loop/                              Benchmark → Extract → Induct and local UI
  facets/                            Existing discovery commands and formats
tests/                               Offline unit and integration regressions
examples/                            Small, independent integration recipes
configs/                             Credential-free configuration templates
docs/                                User guides, boundaries and release evidence
scripts/                             Installation, packaging and service checks
.github/workflows/                    Cross-platform verification
runtime/                             Ignored databases, snapshots and reports
```

## Dependency boundaries

- The core SDK requires Pydantic. No vendor SDK is imported by `import pilon`.
- `pilon.adapters.meilisearch` uses bounded HTTP reads from the standard library.
- `pilon.adapters.langchain` uses the optional `langchain-core` extra. Applications
  install their own model provider package and configure it themselves.
- CLI and Python integrations reuse `model_review.run_benchmark`; they do not
  implement a second decision engine. `benchmarking` owns application/reporting
  glue, while `adapters` only translate external capabilities.
- Existing `commerce`, `loop`, `facets` and SDK imports remain compatible. Moving
  every mature module into new folders would break extensions without improving
  these integration boundaries.

## Adding an integration

1. Implement the adapter under `adapters/`, or publish a separate SDK plugin.
2. Keep imports optional, credentials in environment variables, and network calls
   explicit. Document vendor settings that PILON cannot enforce.
3. Preserve stable IDs, unchanged text, scopes and observed value types. Include
   source limitations instead of inferring an exhaustive schema from a sample.
4. Fingerprint model identity and effective parameters before looking up cached
   reviews. A new source or model version needs a new run directory.
5. Add offline contract tests and a runnable synthetic example. Add a real service
   acceptance check when a local service can be started without credentials.

## What stays local

Meilisearch snapshots are read-only observations, not live schemas or deployed
filters. Benchmark reports never mutate the index. Extract and Induct require
separate decisions. A remote publisher must implement its own destination
idempotency and partial-failure contract through the SDK exporter boundary.

Tests, examples and CI must not silently call paid inference. Generated snapshots,
private datasets, credentials, service volumes and virtual environments stay out
of Git and distributable archives.
