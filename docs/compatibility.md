# Dependency and compatibility policy

PILON 0.4 introduces SDK contracts **1.0** alongside the existing local workflow. It remains an alpha. Package version, contract version, conformity-suite version and SQLite schema version are separate; none silently upgrades the others.

See the [recorded release validation](sdk-release-validation.md) for observed results, the resolved Prefect event-delivery issue and testing limits.

## Controlled dependencies

| Install from this checkout | Added capability |
| --- | --- |
| `pip install .` | Existing PILON workflow and typed SDK; Pydantic v2 is the only direct required third-party dependency. It has its own transitive dependencies. |
| `pip install ".[net]"` | HTTPX and Tenacity network utilities for extensions. |
| `pip install ".[web]"` | FastAPI and Uvicorn runtime inspection. |
| `pip install ".[cli]"` | Typer/Rich `pilon-inspect`; the existing `pilon` command needs no CLI extra. |
| `pip install ".[orchestration]"` | Prefect integration example. |
| `pip install ".[langchain]"` | LangChain Documents and existing chat-model adapter; model providers installed separately. |
| `pip install ".[dev]"` | Tests, lint and package building. |

Installing the base distribution does not install an LLM SDK, HTTP client, orchestrator, web server, vector database or ORM. Optional modules defer their third-party imports until used and report the missing extra. SQLite is the local backend. There is no `db` extra or claimed PostgreSQL backend until an actual supported adapter exists.

## Public extension boundary

Use `pilon.sdk`, `pilon.testing`, `pilon.runtime` and the explicitly documented optional helpers. Avoid depending on private helpers or SQLite table layout. Third-party plugins register with `pilon.plugins` and are selected explicitly.

Contract 1.0 rejects unknown fields and versions. Do not silently add wire fields and claim old strict readers accept them. A future contract change needs explicit version support, fixtures, and migration/rejection behavior. The [JSON schema fixture](../tests/fixtures/sdk-contracts-v1.json) records the current public model shapes; CI detects unintended drift.

The package uses normal prerelease versions while alpha. A passing test run is evidence for the tested versions and fixtures, not a promise that every third-party extension or future release is compatible. Consumers should constrain the supported package range and rerun their own fixture suite during upgrades. The example extension pins the supported 0.4 alpha/minor range.

## Upgrade and interruption checks

The existing command line, callback interfaces and sample files remain supported. The new SDK runtime uses separate `sdk_` tables and does not migrate the old queue into a different execution authority. Migrations preserve existing tables, create a SQLite backup first when modifying an existing database, and reject future schema versions.

Release checks cover:

- contract JSON round trips and schema drift;
- independent extension loading from a built wheel outside the checkout;
- reopening persisted results without another extractor call;
- terminated-process recovery, expired leases and late-worker fencing;
- changed sources/contracts/rules and stale decision history;
- the existing Benchmark, Extract, Induct and commerce regressions;
- optional HTTP, CLI and web behavior with local fixtures.

The CI matrix declares Python 3.11–3.13 on Linux, macOS 15 Intel and Windows. macOS uses the explicit `macos-15-intel` image; this matrix does not certify Apple Silicon. Separate Linux and Windows Prefect jobs start a temporary local server, execute two flows, check four persisted tasks and receipt of a real event, and verify that the extractor ran only once. Logged errors fail the check even if the flow exits successfully. This does not certify a production orchestration deployment.

A separate three-platform job follows the minimal `.[langchain]` installation,
runs the documented offline example twice to verify resume, and previews the
Meilisearch configuration without credentials. A Linux service job checks a real
disposable Meilisearch index. [Adapter quickstart](adapter-quickstart.md).

Build and inspect the release with:

```sh
python -m build --outdir runtime/release-dist
python scripts/check_wheel.py runtime/release-dist
python scripts/check_sdk_install.py runtime/release-dist
```

The last command installs the wheel and independent extension in a clean environment and runs from outside the source checkout. It also starts the offline demo, verifies its Benchmark/Extract/Induct pages over local HTTP, and stops its server. Package downloads may use the network; the extraction fixtures make no inference calls. PyPI publication is a separate release action.

For stronger release acceptance, add `--previous-wheel <previous-release.whl>` to verify a database created by the actual previous package, or `--prefect-flow` to run the real Prefect engine with an isolated temporary local service. These are separate from the fast task-body check. The service test disables Prefect analytics and does not use a cloud account or an inference provider.

Reports remain in `runtime/release-check` (override with `--report-dir`), including Prefect logs on failure. See the [validation record](sdk-release-validation.md) for the versions and results actually tested locally.
