"""Install release and extension wheels in a clean venv outside the checkout.

Usage: python scripts/check_sdk_install.py runtime/release-dist
Add --orchestration to test the Prefect task body and retry configuration without
starting Prefect services. This verifies installation and durable cache reopening;
historical schema migration and process-termination acceptance live in pytest.
Add --previous-wheel PATH to generate a completed legacy demo using that actual
release before upgrading, then verify every legacy table and the migration backup.
--prefect-flow additionally runs the real Prefect engine with a temporary local
server and telemetry disabled; no configured cloud account or service is used.
Only package installation accesses the network; all extraction fixtures are local.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

from check_wheel import ROOT, check_wheel, find_wheel
from check_quickstart import check_quickstart


SMOKE = r'''
import importlib.metadata as metadata
import importlib.resources as resources
import importlib.util
import json
from pathlib import Path
import sys

import pilon
import pilon.sdk
from pilon.runtime import LocalRuntime
from pilon.sdk import ExtractorSpec, FactContract, Signal, load_plugin
from pilon.testing import verify_extractor_v1

phase, expected_version, checkout = sys.argv[1:]
assert sys.prefix != sys.base_prefix, "Smoke check must use an isolated virtualenv"
assert not Path.cwd().resolve().is_relative_to(Path(checkout).resolve())
assert metadata.version("pilon-discovery") == pilon.__version__ == expected_version
assert resources.files("pilon").joinpath("py.typed").is_file()
for name in ("httpx", "tenacity", "fastapi", "uvicorn", "typer", "rich", "prefect", "sqlalchemy"):
    assert importlib.util.find_spec(name) is None, f"Unexpected core dependency: {name}"
import pilon.web
import pilon.inspect_cli
import pilon.net
for name in ("pilon", "pilon.sdk", "pilon.runtime", "pilon_ext_demo"):
    module = __import__(name, fromlist=["__file__"])
    path = Path(module.__file__).resolve()
    assert path.is_relative_to(Path(sys.prefix).resolve()), (name, path)
    assert not path.is_relative_to(Path(checkout).resolve()), (name, path)

signal = Signal(id="installed-demo", namespace="installed", source="fixture", category="bags",
                role="catalog", product_id="bag-1", text="Été 🌿\nLaptop size: 16-inch")
fact = FactContract(key="laptop_size", definition="Labelled laptop size", category="bags",
                    values=("16-inch",), aliases=("Laptop size",))
assert Signal.from_dict(signal.model_dump(mode="json")) == signal
assert FactContract.from_dict(fact.model_dump(mode="json")) == fact
spec = ExtractorSpec(name="demo_extractor", version="0.1.0")
factory = load_plugin("demo_extractor")
report = verify_extractor_v1(factory)
assert report.passed, report.to_dict()
assert report.contract_version == "1.0" and report.semantic_status == "not_evaluated"

class CountedExtractor:
    calls = 0
    def extract(self, signal, fact):
        self.calls += 1
        return factory().extract(signal, fact)

class ForbiddenExtractor:
    def extract(self, signal, fact):
        raise AssertionError("A completed fingerprint must not call the extractor again")

with LocalRuntime("installed.sqlite") as runtime:
    extractor = CountedExtractor() if phase == "first" else ForbiddenExtractor()
    result = runtime.run(signal, fact, extractor, spec=spec)
    result.verify(signal, fact)
    assert result.decision == "present" and result.value == "16-inch", result
    repeated = runtime.run(signal, fact, ForbiddenExtractor(), spec=spec)
    assert repeated == result
    tasks = runtime.list_tasks()
    assert len(tasks) == 1 and tasks[0]["status"] == "SUCCEEDED", tasks
    assert tasks[0]["attempt_count"] == 1 and tasks[0]["evidence_count"] == 1, tasks
    if phase == "first":
        assert extractor.calls == 1
        Path("expected.json").write_text(result.model_dump_json(), encoding="utf-8")
    else:
        assert result.model_dump(mode="json") == json.loads(Path("expected.json").read_text("utf-8"))
print(f"Installed SDK {phase}: external plugin, grounded Unicode evidence, durable cache OK.")
'''


ORCHESTRATION = r'''
import runpy
from pilon.runtime import LocalRuntime
from pilon.sdk import ExtractorSpec

example = runpy.run_path("prefect_flow.py")
task = example["extract_once"]
assert task.retries == example["demo"].retries == 0
assert task.persist_result is False
result = task.fn("orchestration.sqlite")
assert result.decision == "present" and result.value == "16-inch"

class ForbiddenExtractor:
    calls = 0
    spec = ExtractorSpec(name="demo_extractor", version="0.1.0")
    def extract(self, signal, fact):
        self.calls += 1
        raise AssertionError("Unexpected orchestration retry")

blocked = ForbiddenExtractor()
task.fn.__globals__["load_plugin"] = lambda name: lambda: blocked
assert task.fn("orchestration.sqlite") == result
assert blocked.calls == 0

class InterruptedExtractor:
    calls = 0
    spec = ExtractorSpec(name="demo_extractor", version="0.1.0")
    def extract(self, signal, fact):
        self.calls += 1
        raise RuntimeError("Synthetic uncertain result")

uncertain = InterruptedExtractor()
task.fn.__globals__["load_plugin"] = lambda name: lambda: uncertain
for attempt in range(2):
    try:
        task.fn("uncertain.sqlite")
    except Exception:
        pass
    else:
        raise AssertionError("An uncertain call must surface to its caller")
assert uncertain.calls == 1, "UNKNOWN_OUTCOME was automatically retried"
with LocalRuntime("uncertain.sqlite") as runtime:
    assert runtime.list_tasks()[0]["status"] == "UNKNOWN_OUTCOME"
print("Prefect task body: reopened durable cache and no automatic uncertain-call retry OK.")
'''


LEGACY_SNAPSHOT = r'''
import json
from pathlib import Path
import sqlite3

def snapshot(path):
    with sqlite3.connect(path) as connection:
        tables = connection.execute(
            "SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        return {name: {"schema": schema, "rows": connection.execute(
                    'SELECT * FROM "' + name.replace('"', '""') + '" ORDER BY rowid').fetchall()}
                for name, schema in tables if not name.startswith(("sdk_", "sqlite_"))}
'''


def run(command: list[str], *, cwd: Path, env: dict[str, str], **kwargs):
    return subprocess.run(command, cwd=cwd, env=env, check=True, **kwargs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", nargs="?", type=Path, default=ROOT / "dist")
    parser.add_argument("--orchestration", action="store_true")
    parser.add_argument("--prefect-flow", action="store_true",
                        help="Also execute the flow using a temporary local Prefect server")
    parser.add_argument("--previous-wheel", type=Path,
                        help="An actual earlier pilon-discovery wheel for legacy upgrade acceptance")
    parser.add_argument("--report-dir", type=Path, default=ROOT / "runtime" / "release-check",
                        help="Keep synthetic test reports and Prefect logs after temporary cleanup")
    args = parser.parse_args()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    wheel = find_wheel(args.wheel, project)
    check_wheel(wheel, project)
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
           and not k.upper().startswith("PREFECT_")}
    env.update(PYTHONNOUSERSITE="1", PYTHONUTF8="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
               PREFECT_SERVER_ANALYTICS_ENABLED="false",
               PREFECT_SERVER_ALLOW_EPHEMERAL_MODE="false")
    with tempfile.TemporaryDirectory(prefix="pilon-installed-") as temporary:
        workspace = Path(temporary).resolve()
        if workspace.is_relative_to(ROOT):
            raise RuntimeError("Temporary working directory must be outside the checkout")
        cwd = workspace / "consumer"
        cwd.mkdir()
        env["PREFECT_HOME"] = str(workspace / "prefect-home")
        venv = workspace / "venv"
        run([sys.executable, "-I", "-m", "venv", str(venv)], cwd=cwd, env=env)
        scripts = venv / ("Scripts" if os.name == "nt" else "bin")
        python = str(scripts / ("python.exe" if os.name == "nt" else "python"))
        if args.previous_wheel:
            previous = args.previous_wheel.resolve(strict=True)
            run([python, "-I", "-m", "pip", "install", str(previous)], cwd=cwd, env=env)
            run([python, "-I", "-m", "pilon", "loop", "demo", "--db", "installed.sqlite",
                 "--html", "legacy.html", "--output", "legacy.json"], cwd=cwd, env=env)
            run([python, "-I", "-c", LEGACY_SNAPSHOT + '''
from importlib.metadata import version
old_version = version("pilon-discovery")
assert old_version != ''' + repr(project["version"]) + '''
assert json.loads(Path("legacy.json").read_text("utf-8"))["status"] == "completed"
Path("legacy-before.json").write_text(json.dumps(snapshot("installed.sqlite")), encoding="utf-8")
print(f"Prepared legacy database with installed PILON {old_version}.")
'''], cwd=cwd, env=env)
        extension_dist = workspace / "extension-dist"
        run([sys.executable, "-I", "-m", "build", "--wheel", "--outdir", str(extension_dist),
             str(ROOT / "examples" / "pilon-ext-demo")], cwd=cwd, env=env)
        extension, = extension_dist.glob("*.whl")
        run([python, "-I", "-m", "pip", "install", str(wheel), str(extension)], cwd=cwd, env=env)
        for phase in ("first", "reopened"):
            run([python, "-I", "-c", SMOKE, phase, project["version"], str(ROOT)], cwd=cwd, env=env)
        if args.previous_wheel:
            run([python, "-I", "-c", LEGACY_SNAPSHOT + '''
before = json.loads(Path("legacy-before.json").read_text("utf-8"))
assert json.loads(json.dumps(snapshot("installed.sqlite"))) == before
backup, = Path.cwd().glob("installed.sqlite.sdk-backup-*.sqlite")
assert json.loads(json.dumps(snapshot(backup))) == before
with sqlite3.connect(backup) as connection:
    assert not connection.execute("SELECT 1 FROM sqlite_master WHERE name='sdk_tasks'").fetchone()
print("Actual previous-wheel upgrade: legacy tables unchanged and pre-migration backup verified.")
'''], cwd=cwd, env=env)
        run([python, "-I", "-m", "pip", "check"], cwd=cwd, env=env)
        executable = ".exe" if os.name == "nt" else ""
        run([str(scripts / ("pilon" + executable)), "--help"], cwd=cwd, env=env,
            stdout=subprocess.DEVNULL)
        missing = subprocess.run([str(scripts / ("pilon-inspect" + executable)), "--help"],
                                 cwd=cwd, env=env, capture_output=True, text=True)
        assert missing.returncode != 0 and "pilon-discovery[cli]" in missing.stderr
        assert "Traceback" not in missing.stderr
        quickstart = check_quickstart(python, cwd, env=env)
        args.report_dir.mkdir(parents=True, exist_ok=True)
        (args.report_dir / "quickstart-result.json").write_text(
            json.dumps(quickstart, indent=2) + "\n", encoding="utf-8")
        print("Installed HTTP quickstart: Benchmark, Extract and Induct verified; no inference calls.")
        if args.orchestration or args.prefect_flow:
            run([python, "-I", "-m", "pip", "install", f"{wheel}[orchestration]"], cwd=cwd, env=env)
            shutil.copyfile(ROOT / "examples" / "prefect_flow.py", cwd / "prefect_flow.py")
            run([python, "-I", "-c", ORCHESTRATION], cwd=cwd, env=env)
            if args.prefect_flow:
                # Exit code zero alone used to miss EventsWorker failures.
                # Keep the evidence even when validation fails.
                shutil.copyfile(ROOT / "scripts" / "check_prefect.py", cwd / "check_prefect.py")
                args.report_dir.mkdir(parents=True, exist_ok=True)
                for name in ("prefect.log", "prefect-result.json"):
                    (args.report_dir / name).unlink(missing_ok=True)
                try:
                    run([python, "-I", str(cwd / "check_prefect.py"),
                         "--example", str(cwd / "prefect_flow.py"),
                         "--workdir", str(cwd / "prefect-check")], cwd=cwd, env=env, timeout=260)
                finally:
                    args.report_dir.mkdir(parents=True, exist_ok=True)
                    for name in ("prefect.log", "prefect-result.json"):
                        source = cwd / "prefect-check" / name
                        if source.exists():
                            shutil.copyfile(source, args.report_dir / name)
    print("Release wheel and separately installed extension verified outside the source checkout.")


if __name__ == "__main__":
    main()
