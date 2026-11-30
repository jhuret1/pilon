"""Optional adapters inspect the selected runtime without running work."""

import builtins
import importlib
import json
import sqlite3

import pytest


class InspectionRuntime:
    def __init__(self):
        self.tasks = [{"id": "task-1", "status": "UNKNOWN_OUTCOME", "attempts": 1}]
        self.decisions = [{"id": "decision-1", "status": "STALE"}]

    def list_tasks(self, *, recover_expired):
        assert recover_expired is False
        return self.tasks

    def get_task(self, task_id, *, recover_expired):
        assert recover_expired is False
        return next((task for task in self.tasks if task["id"] == task_id), None)

    def list_decisions(self):
        return self.decisions


def client_for(runtime):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from pilon.web import create_app

    return TestClient(create_app(runtime), raise_server_exceptions=False)


def test_web_inspects_the_current_runtime_without_write_routes():
    runtime = InspectionRuntime()
    with client_for(runtime) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/tasks").json() == runtime.tasks
        assert client.get("/tasks/task-1").json() == runtime.tasks[0]
        assert client.get("/decisions").json() == runtime.decisions
        runtime.tasks.append({"id": "task-2", "status": "SUCCEEDED", "attempts": 1})
        assert len(client.get("/tasks").json()) == 2
        assert client.get("/tasks/missing").status_code == 404
        for route in ("/health", "/tasks", "/tasks/task-1", "/decisions"):
            for method in ("post", "put", "patch", "delete"):
                assert getattr(client, method)(route).status_code == 405
        assert client.get("/openapi.json").status_code == 404
    assert runtime.tasks[0]["status"] == "UNKNOWN_OUTCOME"
    assert runtime.tasks[0]["attempts"] == 1


@pytest.mark.parametrize("method,path", [
    ("list_tasks", "/tasks"), ("get_task", "/tasks/task-1"), ("list_decisions", "/decisions"),
])
@pytest.mark.parametrize("serialization_error", [False, True])
def test_web_errors_do_not_expose_runtime_data(monkeypatch, method, path, serialization_error):
    runtime = InspectionRuntime()

    def fail(*args, **kwargs):
        if serialization_error:
            return {"private-content": object()}
        raise ValueError("private-content: source text and connection details")

    monkeypatch.setattr(runtime, method, fail)
    with client_for(runtime) as client:
        response = client.get(path)
        assert response.status_code == 503
        assert response.json() == {"detail": "Runtime inspection unavailable."}
        assert "private-content" not in response.text


@pytest.mark.parametrize("module,factory,extra", [
    ("pilon.web", "create_app", "web"), ("pilon.inspect_cli", "create_cli", "cli"),
])
def test_adapter_imports_are_lazy_and_missing_extras_actionable(monkeypatch, module, factory, extra):
    original_import = builtins.__import__

    def without_extras(name, *args, **kwargs):
        if name.split(".")[0] in {"fastapi", "typer", "rich"}:
            raise ImportError("optional dependency unavailable")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_extras)
    adapter = importlib.reload(importlib.import_module(module))
    with pytest.raises(ImportError, match=rf"pilon-discovery\[{extra}\]"):
        getattr(adapter, factory)(InspectionRuntime()) if extra == "web" else getattr(adapter, factory)()


def test_cli_inspects_a_real_database_and_rejects_missing_paths(tmp_path):
    pytest.importorskip("typer")
    pytest.importorskip("rich")
    from typer.testing import CliRunner
    from pilon.inspect_cli import create_cli
    from pilon.runtime import LocalRuntime
    from pilon.sdk import ExtractionResult, ExtractorSpec, FactContract, Signal

    class UnknownExtractor:
        calls = 0

        def extract(self, signal, fact):
            self.calls += 1
            return ExtractionResult(fact_key=fact.key)

    db = tmp_path / "runtime.sqlite"
    extractor = UnknownExtractor()
    with LocalRuntime(db) as runtime:
        runtime.run(Signal(id="one", source="fixture", category="bags", role="demand", text="Hi"),
                    FactContract(key="size", definition="Size", category="bags"), extractor,
                    spec=ExtractorSpec(name="fixture", version="1"))
        tasks = runtime.list_tasks()
        decisions = runtime.list_decisions()
        with client_for(runtime) as client:
            assert client.get("/tasks").json() == tasks
            assert client.get("/decisions").json() == decisions
    app = create_cli()
    for command, expected in (("tasks", tasks), ("decisions", decisions)):
        result = CliRunner().invoke(app, [command, "--db", str(db)])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == expected
    absent = tmp_path / "does-not-exist.sqlite"
    result = CliRunner().invoke(app, ["tasks", "--db", str(absent)])
    assert result.exit_code != 0
    assert not absent.exists()
    assert extractor.calls == 1


def test_cli_runtime_errors_are_sanitized(tmp_path, monkeypatch):
    pytest.importorskip("typer")
    pytest.importorskip("rich")
    from typer.testing import CliRunner
    from pilon.inspect_cli import create_cli
    import pilon.runtime

    def fail(*args, **kwargs):
        raise RuntimeError("private-content: database details")

    db = tmp_path / "runtime.sqlite"
    db.touch()
    monkeypatch.setattr(pilon.runtime, "LocalRuntime", fail)
    result = CliRunner().invoke(create_cli(), ["tasks", "--db", str(db)])
    assert result.exit_code == 1
    assert "Runtime inspection unavailable." in result.output
    assert "private-content" not in result.output


def test_inspection_does_not_recover_or_retry_an_expired_call(tmp_path):
    pytest.importorskip("typer")
    pytest.importorskip("rich")
    from typer.testing import CliRunner
    from pilon.inspect_cli import create_cli
    from pilon.runtime import LocalRuntime
    from pilon.sdk import ExtractionResult, ExtractorSpec, FactContract, Signal

    class Extractor:
        calls = 0

        def extract(self, signal, fact):
            self.calls += 1
            return ExtractionResult(fact_key=fact.key)

    extractor = Extractor()
    db = tmp_path / "expired.sqlite"
    with LocalRuntime(db) as runtime:
        runtime.run(Signal(id="one", source="fixture", category="bags", role="demand", text="Hi"),
                    FactContract(key="size", definition="Size", category="bags"), extractor,
                    spec=ExtractorSpec(name="fixture", version="1"))
        # Simulate the durable state left by a process lost during a provider call.
        with sqlite3.connect(db) as connection:
            connection.execute("UPDATE sdk_tasks SET status='IN_FLIGHT',lease_until=0")
        task, = runtime.list_tasks(recover_expired=False)
        with client_for(runtime) as client:
            assert client.get("/tasks").json() == [task]
            assert client.get(f"/tasks/{task['id']}").json() == task
        result = CliRunner().invoke(create_cli(), ["tasks", "--db", str(db)])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == [task]
        assert runtime.get_task(task["id"], recover_expired=False)["status"] == "IN_FLIGHT"
    assert extractor.calls == 1
