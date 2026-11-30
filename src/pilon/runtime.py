"""A durable, per-record SDK executor, independent of :mod:`pilon.loop`.

Leases fence local writes, not remote services. An interrupted provider call is
UNKNOWN_OUTCOME and is never retried without an explicit ``on_unknown='retry'``.
That retry cannot promise exactly-once billing; the original attempt stays
unresolved in the audit trail. This module itself makes no network calls.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import math
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Literal
import uuid

from .sdk import (
    ExecutionFingerprint, ExtractionResult, Extractor, ExtractorSpec,
    FactContract, Signal, canonical_json, content_hash,
)


SCHEMA_VERSION = 1
TASK_STATES = frozenset({
    "PENDING", "IN_FLIGHT", "SUCCEEDED", "FAILED", "UNKNOWN_OUTCOME", "CANCELLED",
})


class RuntimeStateError(RuntimeError):
    """An existing task cannot execute under the requested policy."""

    def __init__(self, fingerprint: str, message: str):
        self.fingerprint = fingerprint
        super().__init__(f"{message} ({fingerprint})")


class UnknownOutcome(RuntimeStateError):
    pass


class TaskInFlight(RuntimeStateError):
    pass


class LeaseLost(RuntimeStateError):
    pass


class InvalidExtraction(ValueError):
    """The provider returned a result that failed SDK verification."""


class FutureSchemaVersion(RuntimeError):
    pass


def _positive(value: float, name: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return float(value)


_SCHEMA = (
    """CREATE TABLE sdk_runtime_meta (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), schema_version INTEGER NOT NULL)""",
    """CREATE TABLE sdk_sources (
        namespace TEXT NOT NULL, source TEXT NOT NULL, record_id TEXT NOT NULL,
        revision TEXT NOT NULL, document_hash TEXT NOT NULL, context_hash TEXT NOT NULL,
        updated_at REAL NOT NULL, PRIMARY KEY(namespace,source,record_id))""",
    """CREATE TABLE sdk_facts (
        namespace TEXT NOT NULL, fact_key TEXT NOT NULL, revision TEXT NOT NULL,
        updated_at REAL NOT NULL, PRIMARY KEY(namespace,fact_key))""",
    """CREATE TABLE sdk_executions (
        namespace TEXT NOT NULL, source TEXT NOT NULL, record_id TEXT NOT NULL,
        fact_key TEXT NOT NULL, fingerprint TEXT NOT NULL, updated_at REAL NOT NULL,
        PRIMARY KEY(namespace,source,record_id,fact_key))""",
    """CREATE TABLE sdk_tasks (
        fingerprint TEXT PRIMARY KEY, namespace TEXT NOT NULL, source TEXT NOT NULL,
        record_id TEXT NOT NULL, fact_key TEXT NOT NULL, source_revision TEXT NOT NULL,
        fact_revision TEXT NOT NULL, signal_json TEXT NOT NULL, fact_json TEXT NOT NULL,
        spec_json TEXT NOT NULL, normalization_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN
          ('PENDING','IN_FLIGHT','SUCCEEDED','FAILED','UNKNOWN_OUTCOME','CANCELLED')),
        owner TEXT, lease_until REAL, attempt_count INTEGER NOT NULL DEFAULT 0,
        result_json TEXT, result_hash TEXT, error TEXT,
        created_at REAL NOT NULL, updated_at REAL NOT NULL)""",
    """CREATE TABLE sdk_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL REFERENCES sdk_tasks,
        number INTEGER NOT NULL, owner TEXT NOT NULL, status TEXT NOT NULL,
        started_at REAL NOT NULL, finished_at REAL, error TEXT,
        unresolved INTEGER NOT NULL DEFAULT 0, UNIQUE(fingerprint,number))""",
    """CREATE TABLE sdk_task_events (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        fingerprint TEXT NOT NULL REFERENCES sdk_tasks, kind TEXT NOT NULL,
        owner TEXT, detail_json TEXT NOT NULL, created_at REAL NOT NULL)""",
    """CREATE TABLE sdk_evidence (
        fingerprint TEXT NOT NULL REFERENCES sdk_tasks, evidence_hash TEXT NOT NULL,
        evidence_json TEXT NOT NULL, PRIMARY KEY(fingerprint,evidence_hash))""",
    """CREATE TABLE sdk_decision_events (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT, decision_id TEXT NOT NULL,
        namespace TEXT NOT NULL, fact_key TEXT NOT NULL, action TEXT NOT NULL,
        actor TEXT NOT NULL, actor_kind TEXT NOT NULL
          CHECK(actor_kind IN ('human','agent','policy')),
        status TEXT NOT NULL CHECK(status IN ('ACTIVE','STALE')),
        reason TEXT NOT NULL, created_at REAL NOT NULL)""",
    """CREATE TABLE sdk_decision_dependencies (
        event_sequence INTEGER NOT NULL REFERENCES sdk_decision_events,
        kind TEXT NOT NULL, dependency_key TEXT NOT NULL, revision TEXT NOT NULL,
        PRIMARY KEY(event_sequence,kind,dependency_key))""",
    "CREATE INDEX sdk_tasks_scope ON sdk_tasks(namespace,fact_key)",
    "CREATE INDEX sdk_tasks_leases ON sdk_tasks(status,lease_until)",
    "CREATE INDEX sdk_decisions_latest ON sdk_decision_events(decision_id,sequence)",
    "CREATE INDEX sdk_dependencies_lookup ON sdk_decision_dependencies(kind,dependency_key,revision)",
)


class LocalRuntime:
    """Execute SDK extractions in a file-backed SQLite database.

    ``run`` observes the submitted source and fact as the latest revisions in
    their namespace. Completion never updates those heads. Cached results are
    immutable historical artifacts; ``status(...)["stale"]`` reports whether
    their dependencies still match the latest observed inputs.

    Connections are short-lived, so instances can be shared across threads.
    No background work survives a call to ``run``; no ``close`` is required.
    """

    def __init__(self, path: str | Path, *, lease_seconds: float = 60,
                 heartbeat_interval: float | None = None):
        if str(path) == ":memory:":
            raise ValueError("LocalRuntime requires a durable file path")
        self.path = Path(path).resolve()
        self.lease_seconds = _positive(lease_seconds, "lease_seconds")
        self.heartbeat_interval = _positive(
            self.lease_seconds / 3 if heartbeat_interval is None else heartbeat_interval,
            "heartbeat_interval",
        )
        if self.heartbeat_interval >= self.lease_seconds:
            raise ValueError("heartbeat_interval must be shorter than the lease")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.migration_backup: Path | None = None
        self._migrate()
        db = self._connect()
        try:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
                raise RuntimeError("LocalRuntime requires SQLite WAL mode")
        finally:
            db.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def _transaction(self):
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _migrate(self) -> None:
        # A reserved writer lock serializes migrations. Backup uses a separate
        # reader: sqlite backup on this connection's write transaction can hang.
        existing_database = self.path.exists() and self.path.stat().st_size > 0
        with self._transaction() as db:
            has_meta = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sdk_runtime_meta'"
            ).fetchone()
            if has_meta:
                row = db.execute("SELECT schema_version FROM sdk_runtime_meta WHERE singleton=1").fetchone()
                if row is None:
                    raise RuntimeError("Missing SDK runtime schema version")
                version = row[0]
            else:
                version = 0
            if version > SCHEMA_VERSION:
                raise FutureSchemaVersion(f"SDK runtime schema {version} is newer than {SCHEMA_VERSION}")
            if version < 0:
                raise RuntimeError("Invalid SDK runtime schema version")
            if version == SCHEMA_VERSION:
                return
            if existing_database or db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
                backup = self.path.with_name(
                    f"{self.path.name}.sdk-backup-v{version}-{uuid.uuid4().hex}.sqlite"
                )
                source = self._connect()
                destination = sqlite3.connect(backup)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
                    source.close()
                self.migration_backup = backup
            # Version zero is the pre-sidecar database (possibly an existing Queue).
            for statement in _SCHEMA:
                if has_meta and statement.startswith("CREATE TABLE sdk_runtime_meta"):
                    continue
                db.execute(statement)
            db.execute(
                "INSERT OR REPLACE INTO sdk_runtime_meta(singleton,schema_version) VALUES(1,?)",
                (SCHEMA_VERSION,),
            )

    @staticmethod
    def _event(db, fingerprint, kind, *, owner=None, **detail):
        db.execute(
            "INSERT INTO sdk_task_events(fingerprint,kind,owner,detail_json,created_at) VALUES(?,?,?,?,?)",
            (fingerprint, kind, owner, canonical_json(detail), time.time()),
        )

    @staticmethod
    def _get(db, fingerprint):
        return db.execute("SELECT * FROM sdk_tasks WHERE fingerprint=?", (fingerprint,)).fetchone()

    def _reap(self, db, fingerprint=None) -> list[str]:
        now = time.time()
        sql = "SELECT * FROM sdk_tasks WHERE status='IN_FLIGHT' AND lease_until<=?"
        params: list[Any] = [now]
        if fingerprint is not None:
            sql += " AND fingerprint=?"
            params.append(fingerprint)
        expired = db.execute(sql, params).fetchall()
        for task in expired:
            self._end_attempt(db, task, "UNKNOWN_OUTCOME", "Lease expired; provider outcome is unknown")
        return [task["fingerprint"] for task in expired]

    def recover_expired(self) -> list[str]:
        """Mark only expired leases UNKNOWN_OUTCOME; never execute or reclaim them."""
        with self._transaction() as db:
            return self._reap(db)

    def _end_attempt(self, db, task, status, error=None):
        now = time.time()
        db.execute(
            "UPDATE sdk_attempts SET status=?,finished_at=?,error=?,unresolved=? "
            "WHERE fingerprint=? AND number=? AND owner=? AND status='IN_FLIGHT'",
            (status, now, error, int(status == "UNKNOWN_OUTCOME"), task["fingerprint"],
             task["attempt_count"], task["owner"]),
        )
        db.execute(
            "UPDATE sdk_tasks SET status=?,owner=NULL,lease_until=NULL,error=?,updated_at=? "
            "WHERE fingerprint=?",
            (status, error, now, task["fingerprint"]),
        )
        self._event(db, task["fingerprint"], status, owner=task["owner"], error=error)

    @staticmethod
    def _owns(task, owner) -> bool:
        return bool(task and task["status"] == "IN_FLIGHT" and task["owner"] == owner
                    and task["lease_until"] is not None and task["lease_until"] > time.time())

    def heartbeat(self, fingerprint: str, owner: str) -> None:
        """Renew only the still-live matching owner token, otherwise raise LeaseLost."""
        with self._transaction() as db:
            self._reap(db, fingerprint)
            owned = self._owns(self._get(db, fingerprint), owner)
            if owned:
                now = time.time()
                db.execute("UPDATE sdk_tasks SET lease_until=?,updated_at=? WHERE fingerprint=?",
                           (now + self.lease_seconds, now, fingerprint))
        if not owned:
            raise LeaseLost(fingerprint, "Lease expired or ownership changed")

    @contextmanager
    def _keep_alive(self, fingerprint, owner):
        stop = threading.Event()

        def renew():
            while not stop.wait(self.heartbeat_interval):
                try:
                    self.heartbeat(fingerprint, owner)
                except (LeaseLost, sqlite3.Error):
                    # Completion checks the durable lease even if renewal failed.
                    return

        worker = threading.Thread(target=renew, name="pilon-runtime-heartbeat", daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join()

    def _observe(self, db, signal, fact, fingerprint):
        source_revision, fact_revision = content_hash(signal), content_hash(fact)
        now = time.time()
        source_key = canonical_json([signal.source, signal.id])
        self._invalidate(db, signal.namespace, "source", source_key, source_revision)
        self._invalidate(db, signal.namespace, "fact", fact.key, fact_revision)
        execution_key = canonical_json([signal.source, signal.id, fact.key])
        self._invalidate(db, signal.namespace, "execution", execution_key, fingerprint)
        db.execute(
            "INSERT INTO sdk_sources VALUES(?,?,?,?,?,?,?) ON CONFLICT(namespace,source,record_id) "
            "DO UPDATE SET revision=excluded.revision,document_hash=excluded.document_hash,"
            "context_hash=excluded.context_hash,updated_at=excluded.updated_at",
            (signal.namespace, signal.source, signal.id, source_revision,
             signal.document_hash, signal.context_hash, now),
        )
        db.execute(
            "INSERT INTO sdk_facts VALUES(?,?,?,?) ON CONFLICT(namespace,fact_key) "
            "DO UPDATE SET revision=excluded.revision,updated_at=excluded.updated_at",
            (signal.namespace, fact.key, fact_revision, now),
        )
        db.execute(
            "INSERT INTO sdk_executions VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(namespace,source,record_id,fact_key) "
            "DO UPDATE SET fingerprint=excluded.fingerprint,updated_at=excluded.updated_at",
            (signal.namespace, signal.source, signal.id, fact.key, fingerprint, now),
        )
        return source_revision, fact_revision

    def run(self, signal: Signal, fact: FactContract, extractor: Extractor, *,
            spec: ExtractorSpec, normalization_rules: dict | None = None,
            on_unknown: Literal["fail", "skip", "retry"] = "fail") -> ExtractionResult | None:
        """Return a verified cached/new result; explicit unknown skip returns None.

        A live competing execution raises TaskInFlight. Provider exceptions,
        including interrupts, are re-raised after recording UNKNOWN_OUTCOME.
        Invalid returned results are FAILED and raise InvalidExtraction. Known
        failures/cancellations require ``retry(fingerprint)`` before another run.
        """
        if on_unknown not in ("fail", "skip", "retry"):
            raise ValueError("on_unknown must be fail, skip, or retry")
        signal = Signal.from_dict(Signal.model_dump(signal, mode="json"))
        fact = FactContract.from_dict(FactContract.model_dump(fact, mode="json"))
        spec = ExtractorSpec.from_dict(ExtractorSpec.model_dump(spec, mode="json"))
        if normalization_rules is not None and type(normalization_rules) is not dict:
            raise ValueError("normalization_rules must be a JSON object")
        rules = json.loads(canonical_json(normalization_rules or {}))
        fp = ExecutionFingerprint.build(signal, fact, spec, normalization_rules=rules).digest
        owner = uuid.uuid4().hex
        with self._transaction() as db:
            source_revision, fact_revision = self._observe(db, signal, fact, fp)
            self._reap(db, fp)
            now = time.time()
            db.execute(
                "INSERT OR IGNORE INTO sdk_tasks(fingerprint,namespace,source,record_id,fact_key,"
                "source_revision,fact_revision,signal_json,fact_json,spec_json,normalization_json,"
                "status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,'PENDING',?,?)",
                (fp, signal.namespace, signal.source, signal.id, fact.key, source_revision,
                 fact_revision, canonical_json(signal), canonical_json(fact), canonical_json(spec),
                 canonical_json(rules), now, now),
            )
            task = self._get(db, fp)
            state = task["status"]
            if state == "UNKNOWN_OUTCOME" and on_unknown == "retry":
                self._event(db, fp, "UNKNOWN_RETRY_AUTHORIZED", owner=owner,
                            previous_attempt=task["attempt_count"])
            claimed = state == "PENDING" or (state == "UNKNOWN_OUTCOME" and on_unknown == "retry")
            if claimed:
                number = task["attempt_count"] + 1
                db.execute(
                    "UPDATE sdk_tasks SET status='IN_FLIGHT',owner=?,lease_until=?,"
                    "attempt_count=?,error=NULL,updated_at=? WHERE fingerprint=?",
                    (owner, now + self.lease_seconds, number, now, fp),
                )
                db.execute(
                    "INSERT INTO sdk_attempts(fingerprint,number,owner,status,started_at) "
                    "VALUES(?,?,?,'IN_FLIGHT',?)", (fp, number, owner, now),
                )
                self._event(db, fp, "IN_FLIGHT", owner=owner, attempt=number)
        if state == "SUCCEEDED":
            return self._load_result(task, signal, fact)
        if not claimed:
            if state == "UNKNOWN_OUTCOME":
                if on_unknown == "skip":
                    return None
                raise UnknownOutcome(fp, "Unresolved attempt; choose explicit skip or retry")
            if state == "IN_FLIGHT":
                raise TaskInFlight(fp, "Another owner has a live lease")
            raise RuntimeStateError(fp, f"Task is {state}; call retry() explicitly")
        called = False
        invalid = False
        try:
            with self._keep_alive(fp, owner):
                # Check once more before crossing the provider boundary.
                self.heartbeat(fp, owner)
                called = True
                result = extractor.extract(signal, fact)
                try:
                    if not isinstance(result, ExtractionResult):
                        raise TypeError("Extractor must return ExtractionResult")
                    result = ExtractionResult.from_dict(
                        ExtractionResult.model_dump(result, mode="json")
                    ).verify(signal, fact)
                except (ValueError, TypeError) as exc:
                    invalid = True
                    raise InvalidExtraction(str(exc)) from exc
                self._finish(fp, owner, result)
                return result
        except BaseException as exc:
            state = "FAILED" if invalid else ("UNKNOWN_OUTCOME" if called else "CANCELLED")
            reason = ("Returned result failed SDK verification" if invalid else
                      "Execution interrupted; provider outcome is unknown" if called else
                      "Execution stopped before provider invocation")
            self._abort(fp, owner, state, f"{type(exc).__name__}: {reason}")
            raise

    @staticmethod
    def _load_result(task, signal, fact):
        if task["result_json"] is None:
            raise ValueError("Corrupt successful task: missing result")
        data = json.loads(task["result_json"])
        if content_hash(data) != task["result_hash"]:
            raise ValueError("Corrupt cached result hash")
        return ExtractionResult.from_dict(data).verify(signal, fact)

    def _finish(self, fingerprint, owner, result):
        with self._transaction() as db:
            self._reap(db, fingerprint)
            task = self._get(db, fingerprint)
            owned = self._owns(task, owner)
            if owned:
                for proof in result.evidence:
                    db.execute("INSERT INTO sdk_evidence VALUES(?,?,?)",
                               (fingerprint, content_hash(proof), canonical_json(proof)))
                db.execute("UPDATE sdk_tasks SET result_json=?,result_hash=? WHERE fingerprint=?",
                           (canonical_json(result), content_hash(result), fingerprint))
                self._end_attempt(db, task, "SUCCEEDED")
        if not owned:
            raise LeaseLost(fingerprint, "Refusing to persist a result from a stale owner")

    def _abort(self, fingerprint, owner, state, error):
        with self._transaction() as db:
            self._reap(db, fingerprint)
            task = self._get(db, fingerprint)
            if self._owns(task, owner):
                self._end_attempt(db, task, state, error)

    def retry(self, fingerprint: str) -> None:
        """Requeue only a known FAILED/CANCELLED task. Unknown retries use run()."""
        with self._transaction() as db:
            task = self._get(db, fingerprint)
            if not task or task["status"] not in ("FAILED", "CANCELLED"):
                raise RuntimeStateError(fingerprint, "Only FAILED/CANCELLED tasks can be requeued")
            db.execute("UPDATE sdk_tasks SET status='PENDING',error=NULL,updated_at=? WHERE fingerprint=?",
                       (time.time(), fingerprint))
            self._event(db, fingerprint, "REQUEUED")

    def cancel(self, fingerprint: str) -> dict:
        """Fence active work as UNKNOWN; cancellation cannot undo a provider call."""
        with self._transaction() as db:
            self._reap(db, fingerprint)
            task = self._get(db, fingerprint)
            if task is None:
                raise KeyError(fingerprint)
            if task["status"] == "IN_FLIGHT":
                self._end_attempt(db, task, "UNKNOWN_OUTCOME", "Cancellation after claim; outcome unknown")
            elif task["status"] in ("PENDING", "FAILED"):
                db.execute("UPDATE sdk_tasks SET status='CANCELLED',updated_at=? WHERE fingerprint=?",
                           (time.time(), fingerprint))
                self._event(db, fingerprint, "CANCELLED")
            elif task["status"] == "SUCCEEDED":
                raise RuntimeStateError(fingerprint, "A committed result cannot be cancelled")
            return self._task_view(db, self._get(db, fingerprint))

    @staticmethod
    def _current(db, task):
        source = db.execute(
            "SELECT revision FROM sdk_sources WHERE namespace=? AND source=? AND record_id=?",
            (task["namespace"], task["source"], task["record_id"]),
        ).fetchone()
        fact = db.execute("SELECT revision FROM sdk_facts WHERE namespace=? AND fact_key=?",
                          (task["namespace"], task["fact_key"])).fetchone()
        execution = db.execute(
            "SELECT fingerprint FROM sdk_executions WHERE namespace=? AND source=? "
            "AND record_id=? AND fact_key=?",
            (task["namespace"], task["source"], task["record_id"], task["fact_key"]),
        ).fetchone()
        return bool(source and fact and execution and source[0] == task["source_revision"]
                    and fact[0] == task["fact_revision"] and execution[0] == task["fingerprint"])

    def _task_view(self, db, task):
        view = dict(task)
        view["id"] = task["fingerprint"]
        for key in ("signal_json", "fact_json", "spec_json", "normalization_json"):
            view.pop(key)
        view["result"] = json.loads(view.pop("result_json")) if task["result_json"] else None
        view["stale"] = not self._current(db, task)
        view["evidence_count"] = db.execute(
            "SELECT COUNT(*) FROM sdk_evidence WHERE fingerprint=?", (task["fingerprint"],)
        ).fetchone()[0]
        view["unresolved_attempts"] = db.execute(
            "SELECT COUNT(*) FROM sdk_attempts WHERE fingerprint=? AND unresolved=1",
            (task["fingerprint"],),
        ).fetchone()[0]
        return view

    def status(self, fingerprint: str, *, recover_expired: bool = True) -> dict | None:
        with self._transaction() as db:
            if recover_expired:
                self._reap(db, fingerprint)
            task = self._get(db, fingerprint)
            return self._task_view(db, task) if task else None

    def get_task(self, task_id: str, *, recover_expired: bool = True) -> dict | None:
        """Inspection adapter alias; task IDs are full execution fingerprints."""
        return self.status(task_id, recover_expired=recover_expired)

    def list_tasks(self, *, namespace: str | None = None, status: str | None = None,
                   recover_expired: bool = True) -> list[dict]:
        if status is not None and status not in TASK_STATES:
            raise ValueError("Unknown task status")
        with self._transaction() as db:
            if recover_expired:
                self._reap(db)
            clauses, args = [], []
            for key, value in (("namespace", namespace), ("status", status)):
                if value is not None:
                    clauses.append(f"{key}=?")
                    args.append(value)
            query = "SELECT * FROM sdk_tasks" + (" WHERE " + " AND ".join(clauses) if clauses else "")
            return [self._task_view(db, row) for row in db.execute(query + " ORDER BY created_at,fingerprint", args)]

    def attempts(self, fingerprint: str) -> list[dict]:
        with self._transaction() as db:
            self._reap(db, fingerprint)
            return [dict(row) for row in db.execute(
                "SELECT * FROM sdk_attempts WHERE fingerprint=? ORDER BY number", (fingerprint,))]

    def task_events(self, fingerprint: str) -> list[dict]:
        with self._transaction() as db:
            return [{**dict(row), "detail": json.loads(row["detail_json"])} for row in db.execute(
                "SELECT * FROM sdk_task_events WHERE fingerprint=? ORDER BY sequence", (fingerprint,))]

    @staticmethod
    def _decision_view(db, row):
        return {**dict(row), "dependencies": [dict(dep) for dep in db.execute(
            "SELECT kind,dependency_key,revision FROM sdk_decision_dependencies "
            "WHERE event_sequence=? ORDER BY kind,dependency_key", (row["sequence"],))]}

    def _invalidate(self, db, namespace, kind, key, revision):
        rows = db.execute(
            "SELECT e.* FROM sdk_decision_events e JOIN sdk_decision_dependencies d "
            "ON d.event_sequence=e.sequence WHERE e.namespace=? AND e.status='ACTIVE' "
            "AND d.kind=? AND d.dependency_key=? AND d.revision<>? "
            "AND e.sequence=(SELECT MAX(n.sequence) FROM sdk_decision_events n "
            "WHERE n.decision_id=e.decision_id)", (namespace, kind, key, revision),
        ).fetchall()
        for old in rows:
            cursor = db.execute(
                "INSERT INTO sdk_decision_events(decision_id,namespace,fact_key,action,actor,actor_kind,"
                "status,reason,created_at) VALUES(?,?,?,?,?,'policy','STALE',?,?)",
                (old["decision_id"], namespace, old["fact_key"], old["action"], "runtime",
                 f"{kind} dependency changed: {key}", time.time()),
            )
            db.execute(
                "INSERT INTO sdk_decision_dependencies SELECT ?,kind,dependency_key,revision "
                "FROM sdk_decision_dependencies WHERE event_sequence=?", (cursor.lastrowid, old["sequence"]),
            )

    def record_decision(self, *, fact_key: str, action: str, actor: str,
                        proof_fingerprints: tuple[str, ...] | list[str],
                        namespace: str = "default",
                        actor_kind: Literal["human", "agent", "policy"] = "human",
                        decision_id: str | None = None, reason: str = "") -> dict:
        """Append an ACTIVE event with current fact and successful proof dependencies.

        Actions are caller-defined (e.g. approve/reject/revoke). Reusing a
        decision_id appends a reversal/review; it never edits prior events.
        No product data is published by this method. Empty proof lists are
        allowed for fact-level decisions; they still depend on the current fact.
        """
        for name, value in (("fact_key", fact_key), ("action", action), ("actor", actor),
                            ("namespace", namespace)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be nonempty text")
        if actor_kind not in ("human", "agent", "policy"):
            raise ValueError("actor_kind must be human, agent, or policy")
        if not isinstance(reason, str):
            raise ValueError("reason must be text")
        if decision_id is not None and (not isinstance(decision_id, str) or not decision_id.strip()):
            raise ValueError("decision_id must be nonempty text")
        if not isinstance(proof_fingerprints, (list, tuple)) or any(
            not isinstance(fp, str) for fp in proof_fingerprints
        ):
            raise ValueError("proof_fingerprints must be a list or tuple of fingerprints")
        decision_id = decision_id or uuid.uuid4().hex
        with self._transaction() as db:
            previous = db.execute(
                "SELECT * FROM sdk_decision_events WHERE decision_id=? ORDER BY sequence DESC LIMIT 1",
                (decision_id,),
            ).fetchone()
            if previous and (previous["namespace"], previous["fact_key"]) != (namespace, fact_key):
                raise ValueError("A decision_id cannot move to another namespace or fact")
            fact = db.execute("SELECT revision FROM sdk_facts WHERE namespace=? AND fact_key=?",
                              (namespace, fact_key)).fetchone()
            if fact is None:
                raise ValueError("Observe the fact through run() before recording a decision")
            dependencies = {("fact", fact_key): fact[0]}
            for fp in dict.fromkeys(proof_fingerprints):
                task = self._get(db, fp)
                if (not task or task["status"] != "SUCCEEDED" or not self._current(db, task)
                        or task["namespace"] != namespace or task["fact_key"] != fact_key):
                    raise ValueError("Decision proofs must be current successful tasks in the same namespace/fact")
                self._load_result(task, Signal.from_dict(json.loads(task["signal_json"])),
                                  FactContract.from_dict(json.loads(task["fact_json"])))
                dependencies[("proof", fp)] = task["result_hash"]
                dependencies[("source", canonical_json([task["source"], task["record_id"]]))] = task["source_revision"]
                dependencies[("execution", canonical_json([
                    task["source"], task["record_id"], task["fact_key"],
                ]))] = fp
            cursor = db.execute(
                "INSERT INTO sdk_decision_events(decision_id,namespace,fact_key,action,actor,actor_kind,"
                "status,reason,created_at) VALUES(?,?,?,?,?,?,'ACTIVE',?,?)",
                (decision_id, namespace, fact_key, action, actor, actor_kind, reason, time.time()),
            )
            sequence = cursor.lastrowid
            db.executemany("INSERT INTO sdk_decision_dependencies VALUES(?,?,?,?)",
                           [(sequence, kind, key, revision) for (kind, key), revision in dependencies.items()])
            row = db.execute("SELECT * FROM sdk_decision_events WHERE sequence=?", (sequence,)).fetchone()
            return self._decision_view(db, row)

    def decisions(self, *, namespace: str | None = None, fact_key: str | None = None,
                  include_history: bool = False) -> list[dict]:
        with self._transaction() as db:
            clauses, args = [], []
            if not include_history:
                clauses.append("e.sequence=(SELECT MAX(n.sequence) FROM sdk_decision_events n WHERE n.decision_id=e.decision_id)")
            for key, value in (("namespace", namespace), ("fact_key", fact_key)):
                if value is not None:
                    clauses.append(f"e.{key}=?")
                    args.append(value)
            query = "SELECT e.* FROM sdk_decision_events e" + (" WHERE " + " AND ".join(clauses) if clauses else "")
            return [self._decision_view(db, row) for row in db.execute(query + " ORDER BY e.sequence", args)]

    def decision_events(self, decision_id: str) -> list[dict]:
        with self._transaction() as db:
            return [self._decision_view(db, row) for row in db.execute(
                "SELECT * FROM sdk_decision_events WHERE decision_id=? ORDER BY sequence", (decision_id,))]

    def list_decisions(self, *, namespace: str | None = None, fact_key: str | None = None,
                       include_history: bool = False) -> list[dict]:
        """Inspection adapter alias for decisions()."""
        return self.decisions(namespace=namespace, fact_key=fact_key, include_history=include_history)
