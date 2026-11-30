"""Exercise the installed, offline CLI quickstart over real loopback HTTP.

Usage: python scripts/check_quickstart.py --python VENV_PYTHON --workdir CONSUMER
The caller builds/installs the wheel. CONSUMER must be outside the checkout.
check_quickstart() returns a JSON-compatible report or raises; the command prints
that report. No browser, model provider, or orchestration service is started.
"""

import argparse
import http.client
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
READY = re.compile(r"^PILON background cockpit: http://127\.0\.0\.1:([0-9]+)/$", re.M)
PROBE = """
import importlib.metadata
import json
from pathlib import Path
import sys
import pilon
checkout = Path(sys.argv[1]).resolve()
module = Path(pilon.__file__).resolve()
assert not Path.cwd().resolve().is_relative_to(checkout), 'Consumer is in the checkout'
assert not module.is_relative_to(checkout), f'Source checkout imported: {module}'
assert module.is_relative_to(Path(sys.prefix).resolve()), f'Package not installed: {module}'
version = importlib.metadata.version('pilon-discovery')
assert version == pilon.__version__
print(json.dumps(dict(version=version, module=str(module))))
"""


def installed_interpreter(python: str | Path) -> str:
    # POSIX venv executables are commonly symlinks. Resolving their target runs
    # the base interpreter and silently loses the isolated package installation.
    path = Path(os.path.abspath(python))
    if not path.is_file():
        raise FileNotFoundError(path)
    return str(path)


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Installed quickstart exceeded its timeout")
    return remaining


def _stop(process: subprocess.Popen, timeout: float = 5) -> None:
    """Always reap the owned CLI process, including after a failed HTTP check."""
    if process.poll() is not None:
        return
    try:
        # Windows venv python.exe can be a redirector owning another Python
        # process. Kill this owned tree so its server cannot outlive the launcher.
        # A hidden child has no console for CTRL_BREAK_EVENT.
        if os.name == "nt":
            result = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                    capture_output=True, timeout=timeout,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode and process.poll() is None:
                process.kill()
                process.wait(timeout=timeout)
                raise RuntimeError(f"Could not stop quickstart process tree {process.pid}: "
                                   + result.stderr.decode(errors="replace"))
        else:
            process.send_signal(signal.SIGINT)
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=timeout)


def _ready_port(process: subprocess.Popen, log: Path, deadline: float) -> int:
    while True:
        if process.poll() is not None:
            raise RuntimeError(f"Quickstart exited before readiness: {process.returncode}")
        match = READY.search(log.read_text(encoding="utf-8", errors="replace"))
        if match:
            port = int(match[1])
            if not 0 < port <= 65535:
                raise RuntimeError(f"Invalid loopback port announced: {port}")
            return port
        time.sleep(min(0.05, _remaining(deadline)))


def _get(port: int, path: str, mime: str, deadline: float) -> str:
    # HTTPConnection deliberately bypasses inherited proxy settings and never
    # follows a redirect off loopback.
    connection = http.client.HTTPConnection("127.0.0.1", port,
                                            timeout=min(5, _remaining(deadline)))
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"GET {path}: HTTP {response.status}")
        actual = response.getheader("Content-Type", "").split(";", 1)[0]
        if actual != mime:
            raise RuntimeError(f"GET {path}: expected {mime}, received {actual}")
        body = bytearray()
        while True:
            _remaining(deadline)
            chunk = response.read1(65536)
            if not chunk:
                break
            body.extend(chunk)
            if len(body) > 8 * 1024 * 1024:
                raise RuntimeError(f"GET {path}: unexpectedly large demo response")
        _remaining(deadline)
        return body.decode("utf-8")
    finally:
        connection.close()


def _check_report(snapshot: dict, job_id: str) -> dict:
    """Check real generated stages, rather than accepting an empty HTML shell."""
    assert snapshot["id"] == job_id
    assert snapshot["status"] == "completed" and snapshot["stage"] == "projection", snapshot
    assert snapshot["error"] is None and snapshot["synthetic"] is True
    assert snapshot["benchmark"]["candidates"] == snapshot["candidates"]
    candidates = {row["key"] for row in snapshot["candidates"]}
    assert candidates, "Demo generated no benchmark candidates"
    assert {row["candidate_key"] for row in snapshot["extractions"]} == candidates
    assignments = [row for result in snapshot["extractions"] for row in result["assignments"]]
    assert assignments and all(row["evidence"] for row in assignments), "No extraction evidence"
    projection = snapshot["projection"]
    assert projection["summary"]["status"] == "proposed", projection["summary"]
    assert projection["schema_changes"] and projection["assignment_changes"]
    assert projection["projected_model"] != projection["base_model"]
    assert snapshot["publication"] == {"status": "not_published", "receipts": []}
    stages = {event["detail"]["stage"] for event in snapshot["events"]
              if event["kind"] == "stage_completed"}
    assert {"benchmark", "projection"} <= stages
    assert any(stage.startswith("extract:") for stage in stages)
    assert snapshot["metrics"]["llm_calls"] == 0
    assert snapshot["metrics"]["api_cost_usd"] == 0
    assert snapshot["metrics"]["provider"] == "local_baseline"
    return dict(benchmark_candidates=len(candidates), extract_assignments=len(assignments),
                induct_status=projection["summary"]["status"],
                schema_changes=len(projection["schema_changes"]),
                assignment_changes=len(projection["assignment_changes"]),
                publication="not_published", llm_calls=0)


def check_quickstart(python: str | Path, workdir: Path, *,
                     env: dict[str, str] | None = None, timeout: float = 60) -> dict:
    """Run an installed interpreter in a fresh runtime beneath an external cwd.

    The timeout bounds installation probing, readiness and HTTP checks together;
    shutdown may take up to ten additional seconds. All temporary files are
    removed after the process is stopped. Failures include the CLI log tail.
    """
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    workdir = Path(workdir).resolve(strict=True)
    if not workdir.is_dir() or workdir.is_relative_to(ROOT):
        raise ValueError("Quickstart workdir must be a directory outside the checkout")
    python = installed_interpreter(python)
    clean_env = {key: value for key, value in (os.environ if env is None else env).items()
                 if key.upper() not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
                 and not key.upper().startswith("PILON_")}
    clean_env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1")
    hidden = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryDirectory(prefix="pilon-quickstart-", dir=workdir) as temporary:
        cwd = Path(temporary)
        probe = subprocess.run([python, "-I", "-c", PROBE, str(ROOT)], cwd=cwd,
                               env=clean_env, capture_output=True, text=True, encoding="utf-8",
                               timeout=_remaining(deadline), **hidden)
        if probe.returncode:
            raise RuntimeError(f"Installed package probe failed:\n{probe.stdout}\n{probe.stderr}")
        installed = json.loads(probe.stdout)
        log_path = cwd / "server.log"
        with log_path.open("wb") as output:
            process = subprocess.Popen(
                [python, "-I", "-m", "pilon", "start", "--demo", "--port", "0",
                 "--db", "runtime/background.sqlite"], cwd=cwd, env=clean_env,
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, **hidden)
            try:
                port = _ready_port(process, log_path, deadline)
                routes = []

                def get(path, mime="text/html"):
                    body = _get(port, path, mime, deadline)
                    routes.append(path)
                    return body

                assert "<title>Get started" in get("/start")
                jobs = json.loads(get("/api/jobs", "application/json"))
                assert len(jobs) == 1 and jobs[0]["status"] == "completed", jobs
                job_id = jobs[0]["id"]
                assert re.fullmatch(r"job_[a-f0-9]{20}", job_id), job_id
                api_path = f"/api/jobs/{job_id}"
                snapshot = json.loads(get(api_path, "application/json"))
                states = _check_report(snapshot, job_id)
                benchmark = get(f"/jobs/{job_id}")
                assert 'id="benchmark-data"' in benchmark
                for stage in ("extract", "induct"):
                    assert f'href="/{stage}/{job_id}"' in benchmark, f"Missing {stage} navigation"
                for path, marker in (
                    ("/", "<title>PILON Benchmark</title>"),
                    ("/report", 'id="extract"'),
                    (f"/reports/{job_id}", 'id="extract"'),
                    (f"/extract/{job_id}", "<title>PILON Extract</title>"),
                    (f"/induct/{job_id}", "<title>PILON Induct</title>"),
                ):
                    assert marker in get(path), f"Missing generated view: {path}"
                assert json.loads(_get(port, api_path, "application/json", deadline)) == snapshot
                assert (cwd / "runtime/background.sqlite").is_file()
                if process.poll() is not None:
                    raise RuntimeError(f"Quickstart exited during checks: {process.returncode}")
            except Exception as exc:
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-12000:]
                raise RuntimeError(f"Installed quickstart failed: {exc}\nCLI log:\n{tail}") from exc
            finally:
                _stop(process)
    return dict(status="passed", **installed, base_url=f"http://127.0.0.1:{port}",
                job_id=job_id, routes=routes, states=states, process_stopped=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", required=True, type=Path)
    parser.add_argument("--workdir", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    print(json.dumps(check_quickstart(args.python, args.workdir, timeout=args.timeout), indent=2))


if __name__ == "__main__":
    main()
