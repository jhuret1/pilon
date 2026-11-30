# Local extraction runtime

`pilon.runtime.LocalRuntime` is an additive SQLite executor for one SDK signal
and one fact contract at a time. It does not replace `pilon.loop`, publish product
changes, schedule workflows, or call a provider on its own. The caller supplies
an extractor. The example below runs entirely offline.

```python
from pilon.runtime import LocalRuntime
from pilon.sdk import Evidence, ExtractionResult, ExtractorSpec, FactContract, Signal

class ExampleExtractor:
    def extract(self, signal, fact):
        return ExtractionResult(
            fact_key=fact.key,
            decision="present",
            value=True,
            evidence=(Evidence.from_span(signal, 0, len(signal.text)),),
        )

signal = Signal(
    id="record-1", namespace="demo", source="catalog", category="shoes",
    role="catalog", product_id="shoe-1", text="Waterproof construction",
)
fact = FactContract(
    key="waterproof", category="shoes", definition="Waterproof construction",
    values=(True, False),
)
spec = ExtractorSpec(name="example", version="1")

with LocalRuntime("runtime/sdk.sqlite") as runtime:
    result = runtime.run(signal, fact, ExampleExtractor(), spec=spec)
    task = runtime.list_tasks(namespace="demo")[0]
    review = runtime.record_decision(
        namespace="demo", fact_key=fact.key, action="approve",
        actor="review-agent", actor_kind="agent",
        proof_fingerprints=[task["fingerprint"]],
    )
```

An identical fingerprint returns the verified stored result without invoking the
extractor, including after reopening the database. The fingerprint includes the
source text and context, full fact contract, extractor specification, and
normalization rules. Declare any provider/model/prompt/configuration changes in
`spec`; undeclared changes to an extractor object cannot be detected. Supplying
normalization rules affects identity; this executor does not apply those rules
to source text or values. SDK verification establishes source identity and exact
quotation, not independent semantic entailment.

## Public methods

`LocalRuntime(path, *, lease_seconds=60, heartbeat_interval=None)` requires a
file path. Heartbeats default to one third of the lease duration. Durations must
be positive and finite; the heartbeat interval must be shorter than the lease.
Connections are short-lived. The optional context manager has no persistent
connection to close, and one runtime instance can serve multiple threads.

| Method | Return and behavior |
| --- | --- |
| `run(signal, fact, extractor, *, spec, normalization_rules=None, on_unknown="fail")` | Verified `ExtractionResult`; `None` only for an explicitly skipped unknown execution. |
| `status(fingerprint, *, recover_expired=True)` | Task dictionary, or `None` when absent. |
| `get_task(task_id, *, recover_expired=True)` | Alias for `status`; the full fingerprint is the task ID. |
| `list_tasks(*, namespace=None, status=None, recover_expired=True)` | Task dictionaries, optionally filtered. |
| `attempts(fingerprint)` | Ordered durable attempts; also recovers this task's expired lease. |
| `task_events(fingerprint)` | Ordered execution audit events. |
| `recover_expired()` | Fingerprints whose expired leases were changed to `UNKNOWN_OUTCOME`. Never calls an extractor. |
| `heartbeat(fingerprint, owner)` | Renews an unexpired lease with a matching owner token; otherwise raises `LeaseLost`. |
| `retry(fingerprint)` | Requeues a known `FAILED` or `CANCELLED` task as `PENDING`; does not execute it. |
| `cancel(fingerprint)` | Returns the resulting task. An active execution becomes `UNKNOWN_OUTCOME`; a pending task becomes `CANCELLED`. Does not stop or undo a provider call. |
| `record_decision(*, fact_key, action, actor, proof_fingerprints, namespace="default", actor_kind="human", decision_id=None, reason="")` | Appends and returns an `ACTIVE` decision event. Actor kinds: `human`, `agent`, `policy`. |
| `decisions(*, namespace=None, fact_key=None, include_history=False)` | Latest event per decision by default; all events when requested. |
| `list_decisions(...)` | Same arguments and behavior as `decisions`. |
| `decision_events(decision_id)` | Complete ordered history of one decision. |

Task dictionaries include `id`, `fingerprint`, `namespace`, `source`, `record_id`,
`fact_key`, `status`, `owner`, `lease_until`, `attempt_count`, `result`, `error`,
`stale`, `evidence_count`, and `unresolved_attempts`, plus revision hashes and
timestamps. `result` is a JSON-compatible dictionary, not a Pydantic model.
Timestamps are Unix seconds. Attempt rows retain their owner, number, outcome,
timestamps, and `unresolved` flag. Decision events include their dependencies.

Inspection does not call extractors. `status` and `list_tasks` normally recover
expired leases as bookkeeping. Use `recover_expired=False` for inspection that
must leave task state untouched. Opening the runtime can still initialize or
migrate its schema and configure WAL; it is not a read-only database opener.

## Interruption and retry policy

Claims, attempt creation, and owner tokens are transactional. A separate
heartbeat thread renews the lease during each extraction. A competing call for
the same fingerprint raises `TaskInFlight` while the lease is live. Only an
expired lease is recovered. A different process opening the database does not
invalidate other workers. Expiry uses the machine wall clock; deploy the file
on a single local host with a stable clock.

| Situation | Durable execution state |
| --- | --- |
| Ready for an explicit execution | `PENDING` |
| Claimed with a live lease | `IN_FLIGHT` |
| Verified result, evidence, and success committed together | `SUCCEEDED` |
| Returned result demonstrably fails SDK verification | `FAILED` |
| Provider raises, process dies, lease expires, or active work is cancelled | `UNKNOWN_OUTCOME` |
| Cancelled or interrupted before provider invocation is known to have started | `CANCELLED` |

A provider exception is re-raised after recording the unknown outcome. This
includes a provider's `ValueError`, `KeyboardInterrupt`, or `SystemExit`: an
exception from inside the provider does not establish that no remote call
occurred. A returned invalid result raises `InvalidExtraction` and is a known
failure. Stored errors contain only the exception type and a generic reason;
arbitrary provider error messages are not saved. Source snapshots, verified
results, evidence, and caller-supplied decision reasons are intentionally stored.

After an unknown outcome:

- `on_unknown="fail"` (default) raises `UnknownOutcome` without another call.
- `on_unknown="skip"` returns `None`, keeping the unknown state visible.
- `on_unknown="retry"` explicitly authorizes a new attempt. The original attempt
  stays `UNKNOWN_OUTCOME` with `unresolved=1`, even if the new attempt succeeds.

An explicit retry can duplicate external work or cost. Local leases fence
database writes; they cannot guarantee exactly-once execution at a remote
provider. Late results from an expired/replaced owner raise `LeaseLost` and
cannot overwrite the successful retry. A crash before entering the provider
may also be recovered as unknown: there is no atomic boundary spanning SQLite
and an external call. No automatic retry is provided for known failures either;
call `retry(fingerprint)` and then `run(...)` deliberately.

The result's semantic decision `unknown` is separate from task state
`UNKNOWN_OUTCOME`. A valid, grounded extraction that cannot determine a value
is a successful execution and is cached normally.

## Decision history and staleness

Actions are caller-defined strings such as `approve`, `reject`, or `revoke`.
They record review decisions; they do not publish or mutate product data.
Reusing a `decision_id` appends a reversal or fresh review. Prior events remain
unchanged. An ID cannot move to another namespace or fact.

Every decision depends on the latest observed fact revision. Each supplied
proof fingerprint must be a successful, current task for that namespace and
fact. Its immutable result hash, source revision, and current execution
fingerprint become dependencies. Duplicate proof references do not duplicate
dependencies. An empty proof list is permitted for a fact-level decision; this
does not establish product evidence or approval of a product claim.

At the start of `run`, submitted inputs become the latest observed revisions:

- Source head: `(namespace, source, record_id)`.
- Fact head: `(namespace, fact_key)`.
- Execution head: `(namespace, source, record_id, fact_key)`, including spec and
  normalization rules through the full fingerprint.

A changed dependency appends a `STALE` event with actor kind `policy`, scoped
to affected decisions. Changing source A does not invalidate source B's cached
task or independent decision. A fact change affects its dependents within the
namespace. A spec or normalization change affects decisions using proofs from
that record/fact execution. Old task results remain available as history and
report `stale=True`. Completion never updates any head, so a late old result
cannot replace a newer revision or make old decisions current again.

Submission order defines "latest"; the runtime cannot infer an external
revision order. Intentionally submitting an older input again makes that input
current, but an already stale decision remains stale until an explicit new
review event. Cached historical results can be reused after such a deliberate
reversion. Changing an input outside `run` is not observed automatically.

## SQLite coexistence and migrations

All sidecar tables and indexes use the `sdk_` prefix. Version metadata lives in
`sdk_runtime_meta` independently of SQLite `user_version` and existing Queue
tables. Existing Queue jobs and checkpoints are preserved. WAL mode is enabled
for concurrent readers and writers; results, evidence, attempt completion, and
task status commit in one transaction.

Schema version 1 initializes a new database or adds the sidecar tables to a
pre-sidecar database. Before migrating an existing nonempty database file, the
runtime takes a consistent backup with SQLite's backup API. The backup filename
is `<database>.sdk-backup-v<old-version>-<unique-id>.sqlite`; the creating
instance exposes its path as `migration_backup`. An already current database
is not backed up again. A future SDK schema version is rejected with
`FutureSchemaVersion` before any migration or journal-mode change. Migrations
are serialized by a SQLite write transaction.

The focused tests include real process termination after an event confirms the
extractor has started. They use multiprocessing's `spawn` context and do not
guess process progress using sleeps. They also cover Queue coexistence,
configuration invalidation, retry fencing, cache reuse, evidence uniqueness,
and rollback of incomplete result transactions. All extractors in this suite
are local test doubles; no paid calls are used.
