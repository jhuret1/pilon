# SDK 0.4 alpha validation — 2026-11-30

Implementation tested at `e869d0e`, on Windows with Python 3.13.3 and Pydantic 2.14.4. No inference provider was called and no private review corpus was used.

| Check | Observed result |
| --- | --- |
| Full pytest suite | **1,207 passed, 2 skipped**, no warnings. |
| Skipped tests | Two pre-existing browser schema checks require a configured Node/Playwright runtime. No browser UI was changed in this release. |
| Ruff, compilation and tracked-file release scan | Passed. The release scan is a guardrail, not an exhaustive secret audit. |
| Wheel and source archive | Built; SDK modules, typing marker, schemas, independent example and documentation verified. Generated runtime/build artifacts excluded. |
| Final wheel installed outside the checkout | Passed in a fresh virtual environment, with the independent extension installed separately. |
| Restarted consumer process | Same source/contract reused its stored result without another extractor call. |
| Actual previous-package upgrade | Installed the 0.3.0a1 wheel, created its demo database, upgraded to the final 0.4.0a1 wheel; legacy tables stayed unchanged and the migration backup matched. |
| Forced process termination | Expired in-flight work became `UNKNOWN_OUTCOME`; no automatic provider replay; explicit retry retained the unresolved attempt. |
| Concurrency and invalidation | Late owners could not overwrite results; source, contract and processing changes invalidated dependent decisions. |
| Prefect task body | Cache reuse and no automatic unknown-outcome retry passed. |
| Actual Prefect flow | Both tasks and the flow reached `Completed`; process exited 0 and its temporary local server stopped. **Event delivery was not clean:** `EventsWorker` logged unexplained failures during execution. |

The actual Prefect engine check used the preceding build in the same 0.4 work session; the final wheel was separately revalidated for installation, the independent extension, cache reuse and the 0.3 upgrade. Do not treat this as an end-to-end observability certification of the final package or a production Prefect deployment.

CI declares a Python 3.11–3.13 / Linux–macOS–Windows matrix; those remote results are separate from the local results above. Contract tests verify provenance and execution behavior, not semantic extraction accuracy. The release remains an alpha, and no PyPI publication was performed.
