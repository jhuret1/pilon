# Changelog

## 0.4.0a3 — Integration alpha, 2026-11-30

- Add a fresh-clone adapter quickstart for Windows, macOS/Linux and WSL, including a visible Meilisearch fixture report without inference.
- Create snapshot output directories safely and publish complete files without overwriting concurrent outputs.
- Verify the minimal LangChain installation and resume on three platforms; use an explicit supported macOS image and cancel superseded CI runs.

- Add read-only Meilisearch observations and a declarative index Benchmark workflow.
- Add optional LangChain document/model adapters using the shared evidence validator.
- Freeze source snapshots and bind resumed decisions to explicit adapter identity.
- Export concise HTML, CSV and JSON reports with observed scope and exact quotations.
- Add integration examples, service acceptance checks and documented repository boundaries.
- Consolidate the community workflow on main; keep the project alpha pending external evaluation.
- Update the semantic prompt version: existing runs remain readable, but new inference uses a new output directory.


## 0.4.0a2 — Release candidate, 2026-11-30

- Fix local Prefect acceptance configuration: an unset API URL must not be replaced with an empty string, which broke event delivery even when a flow completed.
- Verify two real Prefect flows, four persisted task runs, receipt of an emitted event, and a single durable extraction; fail release acceptance on logged errors as well as nonzero exits.
- Use the loaded extractor's own specification in the Prefect example.
- Add a fresh-install HTTP quickstart check outside the checkout, covering Benchmark, Extract, Induct and clean process shutdown without inference calls.
- Simplify the first-run guide for Windows, macOS and Linux; add direct links from a completed Benchmark run to its evidence and before/after projection.
- Validate wheel and source-archive contents, and prepare CI artifacts only after the package and orchestration checks pass. No PyPI publication is automated.
- Fix fresh-checkout CI failures by using the runner's existing temporary directory for pytest, instead of assuming an untracked `runtime/` parent already exists.
- Preserve virtual-environment interpreter symlinks in the installed quickstart checker on Linux and macOS.

## 0.4.0a1 — SDK foundation, 2026-11-30

- Add immutable Pydantic v2 SDK contracts, exact Unicode evidence validation and deterministic execution fingerprints.
- Add explicit entry-point extension discovery, public protocols and an independently packaged offline extractor.
- Add a versioned extractor conformity kit; contract conformity is kept separate from semantic accuracy.
- Add an additive SQLite runtime with durable results, leases, uncertain-outcome handling, selective invalidation and reversible decision history.
- Connect SDK extractors to the existing Extract/Induct workflow without replacing its publication checks.
- Add optional HTTP utilities, FastAPI inspection, Typer/Rich inspection and a Prefect example.
- Add installed-wheel/extension, schema, recovery and compatibility checks to CI.
- Preserve existing workflow commands and data formats; no inference calls or external publication are required for the release tests.
