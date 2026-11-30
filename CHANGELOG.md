# Changelog

## 0.4.0a1 — Unreleased

- Add immutable Pydantic v2 SDK contracts, exact Unicode evidence validation and deterministic execution fingerprints.
- Add explicit entry-point extension discovery, public protocols and an independently packaged offline extractor.
- Add a versioned extractor conformity kit; contract conformity is kept separate from semantic accuracy.
- Add an additive SQLite runtime with durable results, leases, uncertain-outcome handling, selective invalidation and reversible decision history.
- Connect SDK extractors to the existing Extract/Induct workflow without replacing its publication checks.
- Add optional HTTP utilities, FastAPI inspection, Typer/Rich inspection and a Prefect example.
- Add installed-wheel/extension, schema, recovery and compatibility checks to CI.
- Preserve existing workflow commands and data formats; no inference calls or external publication are required for the release tests.
