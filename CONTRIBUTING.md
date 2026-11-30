# Contributing to PILON Discovery

Start with `python -m src.pilon demo`. Edit the example under `src/pilon/facets/example/` and rerun the command to see how a new signal affects the proposal.

A good issue includes a small fictional category model, a few input records, the observed result and what you expected. For a proposed product assignment, include the source text and its character range. For a forecast, include the observation dates, count and desired horizon.

Adapters can yield records from an existing data job. Catalog extractors implement a Python callable returning `Spec(label, value, start, end)`. Keep source IDs stable across replays and cover disagreement, missing evidence and duplicate records. [Integration guide](docs/use-case-ecommerce-filter-discovery.md)

Install development tools with `python -m pip install -e ".[dev]"`. Run `python -m pytest -q`, `python -m ruff check src tests` and `python -m build` before submitting a change. Keep examples synthetic or use redistributable data with an explicit license.

See [repository architecture](docs/architecture.md) before adding an integration.
Put optional adapters in `src/pilon/adapters/`, integration tests in
`tests/adapters/`, runnable recipes in `examples/<integration>/`, and generated
outputs under ignored `runtime/`. Existing public SDK imports remain stable.

For the LangChain integration suite, install `.[dev,langchain]` and run
`python -m pytest -q tests/adapters tests/test_index_workflow.py`.
`scripts/check_meilisearch.py` verifies the adapter against a real disposable
loopback service; it creates and removes only its own synthetic index. No
integration test should invoke paid inference or depend on a contributor's keys.
