# SDK 0.4 alpha validation

## 0.4.0a2 — 2026-11-30

Local validation used Windows, Python 3.13.3, Pydantic 2.14.4 and Prefect 3.9.5. All extraction inputs were synthetic; no inference provider was called.

| Check | Observed result |
| --- | --- |
| Full pytest suite | **1,254 passed, 2 skipped**. |
| Skips | Two browser schema checks require a configured Node/Playwright runtime. Navigation is covered by HTML tests and the installed HTTP quickstart, not a visual browser audit. |
| Ruff, compilation and tracked-file release scan | Passed. The release scan is a guardrail, not an exhaustive secret audit. |
| Wheel and source archive | Built and checked for metadata, public SDK, typing marker, UI assets, separately installable extension and release scripts; generated runtime/private artifacts excluded. |
| Actual 0.3.0a1 → 0.4.0a2 upgrade | Passed in a fresh environment outside the checkout; every legacy table remained unchanged and the pre-migration backup matched. |
| Installed SDK and extension | Unicode evidence, separate plugin discovery, persisted result and reopened-process cache reuse passed. |
| Installed HTTP quickstart | Nine loopback routes passed, including Benchmark navigation to Extract/Induct; 5 candidates, 9 evidenced assignments, 1 proposed schema change, no publication and zero LLM calls. Owned server stopped after the check. |
| Actual Prefect engine using the release wheel | **2 completed flows, 4 persisted completed task runs, emitted event received by the server, 1 extractor attempt**. No ERROR/CRITICAL/traceback in the captured log; local server stopped. |
| Uncertain external outcome | Prefect task-body check confirmed that an unknown result is not automatically retried. Existing recovery/lease/non-regression tests also passed. |

### Resolved Prefect issue

The 0.4.0a1 acceptance script set `PREFECT_API_URL=""`. Prefect's flow client started a local server, while the event worker treated the empty string as an explicit server configuration and failed. The old script only checked the flow result and exit code.

The corrected check leaves the URL unset, isolates its profile, and verifies event receipt and stored task states while the local server is alive. Logged errors fail acceptance even with exit code zero. A separate direct run of the standalone example with the URL unset also completed without the event-worker errors. Events are not disabled or hidden.

### Resolved clean-checkout CI issue

The preceding [GitHub run](https://github.com/jhuret1/pilon/actions/runs/46511996189) reported 289 test-setup errors on Windows and Linux: `runtime/pytest-ci` had no parent directory. `runtime/` is deliberately untracked, so it existed locally but not in fresh CI checkouts. The workflow now places pytest's temporary directory under `${{ runner.temp }}`, whose parent already exists. This was separate from Prefect.

CI declares nine OS/Python verification jobs and two real Prefect jobs. Their remote conclusions are recorded in [GitHub Actions](https://github.com/jhuret1/pilon/actions), separately from the local results above. Release artifact upload depends on both groups passing. Prefect logs are retained even on failure. No PyPI publication or production deployment is performed.

Reports from the installed-wheel acceptance are kept locally in `runtime/release-0.4.0a2/checks`; the scripts can reproduce them with `--report-dir`. These checks validate installation, provenance and execution behavior, not semantic extraction accuracy on customer data.

## Historical 0.4.0a1 validation — 2026-11-30

The limitation below was observed before the 0.4.0a2 correction described above.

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
