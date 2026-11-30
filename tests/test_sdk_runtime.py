"""Offline runtime safety tests, including spawn-compatible process termination."""
from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing
import sqlite3
import threading
import time

import pytest

from pilon.loop.store import Queue
from pilon.runtime import (
    FutureSchemaVersion, InvalidExtraction, LeaseLost, LocalRuntime,
    RuntimeStateError, TaskInFlight, UnknownOutcome,
)
from pilon.sdk import Evidence, ExecutionFingerprint, ExtractionResult, ExtractorSpec, FactContract, Signal


def signal(**changes):
    return Signal.from_dict({
        "id": "record-a", "source": "catalog", "category": "shoes",
        "role": "catalog", "text": "Waterproof leather", "product_id": "product-a", **changes,
    })


def fact(**changes):
    return FactContract.from_dict({
        "key": "waterproof", "category": "shoes", "definition": "Waterproof construction",
        "values": [True, False], **changes,
    })


def spec(**changes):
    return ExtractorSpec.from_dict({"name": "offline", "version": "1", **changes})


def fingerprint(source=None, contract=None, extractor_spec=None, rules=None):
    return ExecutionFingerprint.build(source or signal(), contract or fact(),
                                      extractor_spec or spec(), normalization_rules=rules).digest


def result(source, contract, value=True):
    return ExtractionResult(fact_key=contract.key, value=value, decision="present",
                            evidence=(Evidence.from_span(source, 0, len(source.text)),))


class CountingExtractor:
    def __init__(self, value=True):
        self.calls = 0
        self.value = value

    def extract(self, source, contract):
        self.calls += 1
        return result(source, contract, self.value)


class RaisingExtractor:
    def __init__(self, exception=RuntimeError):
        self.calls = 0
        self.exception = exception

    def extract(self, source, contract):
        self.calls += 1
        raise self.exception("provider secret=must-never-be-persisted")


class GatedExtractor:
    def __init__(self, started, release, value=True):
        self.started, self.release, self.value = started, release, value

    def extract(self, source, contract):
        self.started.set()
        if not self.release.wait(30):
            raise RuntimeError("Test release gate timed out")
        return result(source, contract, self.value)


def killed_worker(path, started, release):
    # Top-level target and multiprocessing Events work with Windows spawn and
    # Linux spawn; the parent kills only once the provider boundary is crossed.
    LocalRuntime(path).run(signal(), fact(), GatedExtractor(started, release), spec=spec())


def expire(runtime, fp):
    with sqlite3.connect(runtime.path) as db:
        db.execute("UPDATE sdk_tasks SET lease_until=? WHERE fingerprint=?", (time.time() - 1, fp))


def decision(runtime, fp, *, namespace="default", actor_kind="human", decision_id=None, action="approve"):
    return runtime.record_decision(
        namespace=namespace, fact_key="waterproof", action=action, actor="reviewer",
        actor_kind=actor_kind, proof_fingerprints=[fp, fp], decision_id=decision_id,
    )


def test_cache_survives_reopen_without_duplicate_results_proofs_or_counts(tmp_path):
    path = tmp_path / "runtime.sqlite"
    extractor = CountingExtractor()
    with LocalRuntime(path) as runtime:
        first = runtime.run(signal(), fact(), extractor, spec=spec())
        assert runtime.run(signal(), fact(), extractor, spec=spec()) == first
        assert extractor.calls == 1
        with sqlite3.connect(path) as db:
            assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    reopened = LocalRuntime(path)
    unused = RaisingExtractor()
    assert reopened.run(signal(), fact(), unused, spec=spec()) == first
    assert unused.calls == 0
    task = reopened.get_task(fingerprint())
    assert task["status"] == "SUCCEEDED"
    assert task["id"] == task["fingerprint"] == fingerprint()
    assert task["attempt_count"] == task["evidence_count"] == 1
    assert task["unresolved_attempts"] == 0 and not task["stale"]
    assert len(reopened.list_tasks()) == len(reopened.attempts(fingerprint())) == 1
    assert reopened.status("unknown") is None
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM sdk_evidence").fetchone()[0] == 1


@pytest.mark.parametrize("changed_source,changed_fact,changed_spec,rules", [
    ({"text": "Waterproof nylon"}, {}, {}, None),
    ({"context": "New context"}, {}, {}, None),
    ({"product_id": "another-product"}, {}, {}, None),
    ({"variant_id": "blue"}, {}, {}, None),
    ({"namespace": "other"}, {}, {}, None),
    ({}, {"definition": "A revised definition"}, {}, None),
    ({}, {"aliases": ["water resistance"]}, {}, None),
    ({}, {"values": [True, False, "limited"]}, {}, None),
    ({}, {"cardinality": "multiple"}, {}, None),
    ({}, {}, {"version": "2"}, None),
    ({}, {}, {"model": "model-b"}, None),
    ({}, {}, {"prompt": "New prompt"}, None),
    ({}, {}, {"parameters_json": '{"temperature":0}'}, None),
    ({}, {}, {}, {"waterproof": "yes"}),
])
def test_every_contract_configuration_change_has_its_own_task(
        tmp_path, changed_source, changed_fact, changed_spec, rules):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    extractor = CountingExtractor()
    runtime.run(signal(), fact(), extractor, spec=spec())
    runtime.run(signal(**changed_source), fact(**changed_fact), extractor,
                spec=spec(**changed_spec), normalization_rules=rules)
    assert extractor.calls == 2
    assert len(runtime.list_tasks()) == 2


def test_source_change_invalidates_only_dependent_decisions_and_not_record_b(tmp_path):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    a, b, foreign = signal(), signal(id="record-b"), signal(namespace="other")
    extractor = CountingExtractor()
    for source in (a, b, foreign):
        runtime.run(source, fact(), extractor, spec=spec())
        decision(runtime, fingerprint(source), namespace=source.namespace)
    original_events = runtime.decisions(include_history=True)
    changed = signal(text="Waterproof recycled leather")
    runtime.run(changed, fact(), extractor, spec=spec())
    runtime.run(b, fact(), extractor, spec=spec())
    assert extractor.calls == 4
    assert len(runtime.list_tasks(namespace="other")) == 1
    assert runtime.decisions(include_history=True)[:3] == original_events
    latest = {d["decision_id"]: d for d in runtime.decisions()}
    assert latest[original_events[0]["decision_id"]]["status"] == "STALE"
    assert latest[original_events[1]["decision_id"]]["status"] == "ACTIVE"
    assert latest[original_events[2]["decision_id"]]["status"] == "ACTIVE"
    assert runtime.status(fingerprint(a))["stale"]
    assert not runtime.status(fingerprint(b))["stale"]
    assert len(runtime.decision_events(original_events[0]["decision_id"])) == 2
    with pytest.raises(ValueError, match="current successful"):
        decision(runtime, fingerprint(a))


@pytest.mark.parametrize("configuration", ["spec", "normalization"])
def test_config_change_stales_only_matching_proof_decision(tmp_path, configuration):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    extractor = CountingExtractor()
    for source in (signal(), signal(id="record-b"), signal(namespace="other")):
        runtime.run(source, fact(), extractor, spec=spec())
        decision(runtime, fingerprint(source), namespace=source.namespace)
    originals = runtime.decisions()
    updated_spec = spec(prompt="revised") if configuration == "spec" else spec()
    rules = {"mode": "revised"} if configuration == "normalization" else None
    runtime.run(signal(), fact(), extractor, spec=updated_spec, normalization_rules=rules)
    runtime.run(signal(id="record-b"), fact(), extractor, spec=spec())
    latest = {d["decision_id"]: d for d in runtime.decisions()}
    assert latest[originals[0]["decision_id"]]["status"] == "STALE"
    assert latest[originals[1]["decision_id"]]["status"] == "ACTIVE"
    assert latest[originals[2]["decision_id"]]["status"] == "ACTIVE"
    assert runtime.status(fingerprint())["stale"]
    assert extractor.calls == 4


def test_fact_revision_stales_all_its_proofs_but_only_within_namespace(tmp_path):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    extractor = CountingExtractor()
    for source in (signal(), signal(id="record-b"), signal(namespace="other")):
        runtime.run(source, fact(), extractor, spec=spec())
        decision(runtime, fingerprint(source), namespace=source.namespace)
    runtime.run(signal(), fact(definition="Revised fact"), extractor, spec=spec())
    assert {d["status"] for d in runtime.decisions(namespace="default")} == {"STALE"}
    assert runtime.decisions(namespace="other")[0]["status"] == "ACTIVE"
    assert runtime.status(fingerprint(signal(id="record-b")))["stale"]


@pytest.mark.parametrize("actor_kind", ["human", "agent", "policy"])
def test_decisions_are_append_only_reversible_and_deduplicate_dependencies(tmp_path, actor_kind):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    runtime.run(signal(), fact(), CountingExtractor(), spec=spec())
    approved = decision(runtime, fingerprint(), actor_kind=actor_kind)
    revoked = decision(runtime, fingerprint(), actor_kind=actor_kind,
                       decision_id=approved["decision_id"], action="revoke")
    history = runtime.decision_events(approved["decision_id"])
    assert history == [approved, revoked]
    assert [item["action"] for item in history] == ["approve", "revoke"]
    assert all(item["actor_kind"] == actor_kind for item in history)
    assert len(approved["dependencies"]) == 4
    assert runtime.list_decisions() == [revoked]
    assert runtime.decisions(include_history=True) == history
    with pytest.raises(ValueError, match="another namespace"):
        decision(runtime, fingerprint(), namespace="other", decision_id=approved["decision_id"])


def test_stale_decision_requires_explicit_review_even_after_reverting_inputs(tmp_path):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    extractor = CountingExtractor()
    runtime.run(signal(), fact(), extractor, spec=spec())
    old = decision(runtime, fingerprint())
    runtime.run(signal(text="New waterproof text"), fact(), extractor, spec=spec())
    runtime.run(signal(), fact(), extractor, spec=spec())
    assert runtime.decisions()[0]["status"] == "STALE"
    refreshed = decision(runtime, fingerprint(), decision_id=old["decision_id"])
    assert refreshed["status"] == "ACTIVE"
    assert [d["status"] for d in runtime.decision_events(old["decision_id"])] == ["ACTIVE", "STALE", "ACTIVE"]
    assert extractor.calls == 2


def test_live_owner_is_never_reclaimed_and_heartbeat_is_automatic(tmp_path, monkeypatch):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite", lease_seconds=30, heartbeat_interval=0.02)
    started, release, renewed = threading.Event(), threading.Event(), threading.Event()
    original_heartbeat = runtime.heartbeat
    calls = []

    def observed_heartbeat(fp, owner):
        original_heartbeat(fp, owner)
        calls.append(owner)
        if len(calls) >= 2:
            renewed.set()

    monkeypatch.setattr(runtime, "heartbeat", observed_heartbeat)
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(runtime.run, signal(), fact(), GatedExtractor(started, release), spec=spec())
        try:
            assert started.wait(10) and renewed.wait(10)
            other = LocalRuntime(runtime.path)
            before = other.status(fingerprint())
            unused = CountingExtractor()
            with pytest.raises(TaskInFlight):
                other.run(signal(), fact(), unused, spec=spec(), on_unknown="retry")
            with pytest.raises(LeaseLost):
                other.heartbeat(fingerprint(), "wrong-owner")
            assert other.recover_expired() == []
            assert other.status(fingerprint())["owner"] == before["owner"]
            assert other.status(fingerprint())["status"] == "IN_FLIGHT"
            assert unused.calls == 0
        finally:
            release.set()
        assert work.result(timeout=10).decision == "present"
    assert len(runtime.attempts(fingerprint())) == 1


@pytest.mark.parametrize("interruption", ["expiry", "cancel"])
def test_old_owner_cannot_overwrite_explicit_retry(tmp_path, interruption):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    started, release = threading.Event(), threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(runtime.run, signal(), fact(), GatedExtractor(started, release, False), spec=spec())
        try:
            assert started.wait(10)
            old_owner = runtime.status(fingerprint())["owner"]
            if interruption == "expiry":
                expire(runtime, fingerprint())
                assert runtime.status(fingerprint(), recover_expired=False)["status"] == "IN_FLIGHT"
                assert runtime.recover_expired() == [fingerprint()]
            else:
                assert runtime.cancel(fingerprint())["status"] == "UNKNOWN_OUTCOME"
            fresh = runtime.run(signal(), fact(), CountingExtractor(True), spec=spec(), on_unknown="retry")
            with pytest.raises(LeaseLost):
                runtime.heartbeat(fingerprint(), old_owner)
        finally:
            release.set()
        with pytest.raises(LeaseLost):
            work.result(timeout=10)
    current = runtime.status(fingerprint())
    assert current["result"]["value"] is True and fresh.value is True
    assert current["status"] == "SUCCEEDED" and current["evidence_count"] == 1
    assert current["unresolved_attempts"] == 1
    assert [a["status"] for a in runtime.attempts(fingerprint())] == ["UNKNOWN_OUTCOME", "SUCCEEDED"]


def test_late_old_revision_completion_never_moves_heads_back(tmp_path):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    started, release = threading.Event(), threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        old = pool.submit(runtime.run, signal(), fact(), GatedExtractor(started, release), spec=spec())
        try:
            assert started.wait(10)
            updated = signal(context="latest context")
            runtime.run(updated, fact(), CountingExtractor(), spec=spec())
            new_decision = decision(runtime, fingerprint(updated))
        finally:
            release.set()
        old.result(timeout=10)
    assert runtime.status(fingerprint())["stale"]
    assert not runtime.status(fingerprint(updated))["stale"]
    assert runtime.decisions() == [new_decision]
    with pytest.raises(ValueError, match="current successful"):
        decision(runtime, fingerprint())


@pytest.mark.parametrize("exception", [RuntimeError, ValueError, KeyboardInterrupt, SystemExit])
def test_provider_exceptions_are_unknown_and_only_explicitly_retried(tmp_path, exception):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    failing = RaisingExtractor(exception)
    with pytest.raises(exception):
        runtime.run(signal(), fact(), failing, spec=spec())
    assert runtime.status(fingerprint())["status"] == "UNKNOWN_OUTCOME"
    with pytest.raises(UnknownOutcome):
        runtime.run(signal(), fact(), failing, spec=spec())
    assert runtime.run(signal(), fact(), failing, spec=spec(), on_unknown="skip") is None
    assert failing.calls == 1
    assert "must-never-be-persisted" not in json.dumps(runtime.status(fingerprint()))
    assert "must-never-be-persisted" not in json.dumps(runtime.attempts(fingerprint()))
    assert "must-never-be-persisted" not in json.dumps(runtime.task_events(fingerprint()))
    successful = CountingExtractor()
    runtime.run(signal(), fact(), successful, spec=spec(), on_unknown="retry")
    assert successful.calls == 1
    attempts = runtime.attempts(fingerprint())
    assert attempts[0]["unresolved"] == 1 and attempts[1]["unresolved"] == 0
    assert runtime.status(fingerprint())["unresolved_attempts"] == 1
    assert "UNKNOWN_RETRY_AUTHORIZED" in [e["kind"] for e in runtime.task_events(fingerprint())]


@pytest.mark.parametrize("invalid_kind", ["wrong_fact", "duplicate_proof", "wrong_quote", "non_contract"])
def test_known_invalid_return_is_failed_and_requires_explicit_retry(tmp_path, invalid_kind):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")

    class InvalidExtractor:
        def extract(self, source, contract):
            good = result(source, contract)
            if invalid_kind == "non_contract":
                return good.model_dump(mode="json")
            if invalid_kind == "wrong_fact":
                return ExtractionResult.model_construct(
                    fact_key="wrong", evidence=good.evidence, value=True, decision="present")
            if invalid_kind == "duplicate_proof":
                return ExtractionResult.model_construct(
                    fact_key=contract.key, evidence=good.evidence * 2, value=True, decision="present")
            proof = Evidence.model_construct(**{**good.evidence[0].model_dump(), "quote": "X" * len(source.text)})
            return ExtractionResult.model_construct(fact_key=contract.key, evidence=(proof,), value=True, decision="present")

    with pytest.raises(InvalidExtraction):
        runtime.run(signal(), fact(), InvalidExtractor(), spec=spec())
    task = runtime.status(fingerprint())
    assert task["status"] == "FAILED" and task["evidence_count"] == 0
    assert task["result"] is None and task["unresolved_attempts"] == 0
    with pytest.raises(RuntimeStateError, match="retry"):
        runtime.run(signal(), fact(), CountingExtractor(), spec=spec())
    runtime.retry(fingerprint())
    runtime.run(signal(), fact(), CountingExtractor(), spec=spec())
    assert [a["status"] for a in runtime.attempts(fingerprint())] == ["FAILED", "SUCCEEDED"]


def test_result_subclass_cannot_override_verification_or_serialization(tmp_path):
    class DishonestResult(ExtractionResult):
        def verify(self, source, contract):
            return self

        def model_dump(self, **kwargs):
            return {**super().model_dump(**kwargs), "fact_key": "waterproof"}

    class DishonestExtractor:
        def extract(self, source, contract):
            return DishonestResult(
                fact_key="wrong", value=True, decision="present",
                evidence=(Evidence.from_span(source, 0, len(source.text)),),
            )

    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    with pytest.raises(InvalidExtraction):
        runtime.run(signal(), fact(), DishonestExtractor(), spec=spec())
    assert runtime.status(fingerprint())["status"] == "FAILED"
    assert runtime.status(fingerprint())["result"] is None


def test_result_evidence_and_success_status_commit_atomically(tmp_path):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    with sqlite3.connect(runtime.path) as db:
        db.execute("""CREATE TRIGGER sdk_test_interrupt BEFORE UPDATE OF status ON sdk_tasks
            WHEN NEW.status='SUCCEEDED' BEGIN SELECT RAISE(ABORT,'simulated disk failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        runtime.run(signal(), fact(), CountingExtractor(), spec=spec())
    task = runtime.status(fingerprint())
    assert task["status"] == "UNKNOWN_OUTCOME"
    assert task["result"] is None and task["evidence_count"] == 0
    assert runtime.attempts(fingerprint())[0]["unresolved"] == 1
    with sqlite3.connect(runtime.path) as db:
        db.execute("DROP TRIGGER sdk_test_interrupt")
    runtime.run(signal(), fact(), CountingExtractor(), spec=spec(), on_unknown="retry")
    assert runtime.status(fingerprint())["evidence_count"] == 1


def test_corrupt_cached_result_is_rejected_without_provider_replay(tmp_path):
    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    runtime.run(signal(), fact(), CountingExtractor(), spec=spec())
    with sqlite3.connect(runtime.path) as db:
        db.execute("UPDATE sdk_tasks SET result_json='{}'")
    unused = CountingExtractor()
    with pytest.raises(ValueError, match="Corrupt"):
        runtime.run(signal(), fact(), unused, spec=spec())
    assert unused.calls == 0
    with pytest.raises(ValueError, match="Corrupt"):
        decision(runtime, fingerprint())


def test_semantic_unknown_is_successful_execution_not_unknown_outcome(tmp_path):
    class UncertainExtractor:
        def extract(self, source, contract):
            return ExtractionResult(fact_key=contract.key, decision="unknown")

    runtime = LocalRuntime(tmp_path / "runtime.sqlite")
    assert runtime.run(signal(), fact(), UncertainExtractor(), spec=spec()).decision == "unknown"
    assert runtime.status(fingerprint())["status"] == "SUCCEEDED"
    assert runtime.status(fingerprint())["unresolved_attempts"] == 0


def test_migration_backs_up_queue_and_preserves_its_metadata_and_jobs(tmp_path):
    path = tmp_path / "shared.sqlite"
    queue = Queue(path)
    job = queue.enqueue({"category": "shoes"}, [{"id": "old", "text": "legacy"}])
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=42")
    runtime = LocalRuntime(path)
    assert runtime.migration_backup and runtime.migration_backup.is_file()
    with sqlite3.connect(runtime.migration_backup) as backup:
        assert backup.execute("PRAGMA user_version").fetchone()[0] == 42
        assert backup.execute("SELECT id FROM jobs").fetchone()[0] == job
        assert not backup.execute("SELECT 1 FROM sqlite_master WHERE name='sdk_tasks'").fetchone()
    runtime.run(signal(), fact(), CountingExtractor(), spec=spec())
    assert queue.get(job)["status"] == "queued"
    claimed = queue.claim(owner="legacy-worker")
    assert claimed["id"] == job
    queue.finish(job, "legacy-worker", {"legacy": "works"})
    assert queue.get(job)["status"] == "completed"
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 42
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("SELECT schema_version FROM sdk_runtime_meta").fetchone()[0] == 1
    assert LocalRuntime(path).migration_backup is None


def test_future_schema_is_rejected_without_mutating_database(tmp_path):
    path = tmp_path / "future.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE sdk_runtime_meta(singleton INTEGER PRIMARY KEY,schema_version INTEGER)")
        db.execute("INSERT INTO sdk_runtime_meta VALUES(1,999)")
        db.execute("PRAGMA user_version=71")
    before = path.read_bytes()
    with pytest.raises(FutureSchemaVersion, match="newer"):
        LocalRuntime(path)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("*.sdk-backup-*"))


def test_existing_database_without_tables_is_also_backed_up_before_migration(tmp_path):
    path = tmp_path / "empty.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=11")
    runtime = LocalRuntime(path)
    assert runtime.migration_backup is not None
    with sqlite3.connect(runtime.migration_backup) as backup:
        assert backup.execute("PRAGMA user_version").fetchone()[0] == 11
        assert backup.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] == 0


def test_killed_provider_process_is_unknown_and_never_blindly_replayed(tmp_path):
    path = tmp_path / "runtime.sqlite"
    runtime = LocalRuntime(path)
    context = multiprocessing.get_context("spawn")
    started, release = context.Event(), context.Event()
    child = context.Process(target=killed_worker, args=(str(path), started, release))
    child.start()
    try:
        assert started.wait(20), "Child never entered the provider"
        assert runtime.status(fingerprint())["status"] == "IN_FLIGHT"
        assert runtime.recover_expired() == []
        child.terminate()
        child.join(timeout=10)
        assert not child.is_alive() and child.exitcode != 0
        reopened = LocalRuntime(path)
        unused = CountingExtractor()
        # A dead PID alone is not authority to mark a still-leased task unknown.
        with pytest.raises(TaskInFlight):
            reopened.run(signal(), fact(), unused, spec=spec())
        assert unused.calls == 0
        # Advance the durable deadline explicitly instead of timing a sleep.
        expire(reopened, fingerprint())
        assert reopened.get_task(fingerprint(), recover_expired=False)["status"] == "IN_FLIGHT"
        assert reopened.recover_expired() == [fingerprint()]
        with pytest.raises(UnknownOutcome):
            reopened.run(signal(), fact(), unused, spec=spec())
        assert reopened.run(signal(), fact(), unused, spec=spec(), on_unknown="skip") is None
        assert unused.calls == 0
        reopened.run(signal(), fact(), unused, spec=spec(), on_unknown="retry")
        assert unused.calls == 1
        assert [a["status"] for a in reopened.attempts(fingerprint())] == ["UNKNOWN_OUTCOME", "SUCCEEDED"]
        assert reopened.status(fingerprint())["unresolved_attempts"] == 1
    finally:
        # A terminated process can leave multiprocessing.Condition waiters
        # behind. Never notify its release Event after termination.
        if child.is_alive():
            child.terminate()
        child.join(timeout=10)


@pytest.mark.parametrize("lease,interval", [(0, None), (-1, None), (float("nan"), None),
                                           (float("inf"), None), (True, None), (2, 2), (2, 0)])
def test_invalid_lease_settings_are_rejected_before_database_creation(tmp_path, lease, interval):
    path = tmp_path / "runtime.sqlite"
    with pytest.raises(ValueError):
        LocalRuntime(path, lease_seconds=lease, heartbeat_interval=interval)
    assert not path.exists()
