"""Run real Prefect flows and verify received events, without a cloud account.

Run with the Python environment that contains PILON, its demo extension and the
orchestration extra. The subprocess and local server are bounded; logs and the
JSON result remain under --workdir for diagnosis. No inference provider is used.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys


def local_environment(base: dict[str, str], home: Path) -> dict[str, str]:
    env = {k: v for k, v in base.items()
           if not k.upper().startswith('PREFECT_')
           and k.upper() not in {'PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV'}}
    env.update(PYTHONUTF8='1', PYTHONNOUSERSITE='1',
               PREFECT_HOME=str(home.resolve()),
               PREFECT_PROFILES_PATH=str((home / 'profiles.toml').resolve()),
               PREFECT_SERVER_ANALYTICS_ENABLED='false',
               PREFECT_CLOUD_ENABLE_ORCHESTRATION_TELEMETRY='false',
               PREFECT_SERVER_ALLOW_EPHEMERAL_MODE='true',
               PREFECT_SERVER_EPHEMERAL_STARTUP_TIMEOUT_SECONDS='120',
               PREFECT_LOGGING_COLORS='false')
    # Crucial: absent is not the same as ''. Prefect's EventsWorker selects a
    # running-server client for any string URL, even an empty one.
    assert 'PREFECT_API_URL' not in env
    return env


def validate_run(returncode: int, output: str, report: dict | None) -> None:
    if returncode != 0:
        raise RuntimeError(f'Prefect subprocess failed (exit {returncode}); inspect prefect.log')
    if re.search(r'\b(?:ERROR|CRITICAL)\b|EventsWorker.*failed|Traceback \(most recent call last\)', output):
        raise RuntimeError('Prefect logged an error despite process completion; inspect prefect.log')
    if not report or report.get('status') != 'passed':
        raise RuntimeError('Prefect produced no successful validation report')
    if (report.get('completed_tasks') != 4 or report.get('completed_flows') != 2
            or report.get('marker_received') is not True or report.get('extractor_attempts') != 1):
        raise RuntimeError('Missing task/event delivery or unexpected extraction replay')


def run_check(example: Path, workdir: Path) -> dict:
    workdir.mkdir(parents=True, exist_ok=True)
    workdir = workdir.resolve()
    report_path = workdir / 'prefect-result.json'
    report_path.unlink(missing_ok=True)
    env = local_environment(dict(os.environ), workdir / 'prefect-home')
    command = [sys.executable, '-I', str(Path(__file__).resolve()), '--child',
               '--example', str(example.resolve()), '--workdir', str(workdir)]
    options = ({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt'
               else {'start_new_session': True})
    with (workdir / 'prefect.log').open('w', encoding='utf-8') as log:
        process = subprocess.Popen(command, cwd=workdir, env=env, stdout=log,
                                   stderr=subprocess.STDOUT, **options)
        try:
            returncode = process.wait(timeout=240)
        except subprocess.TimeoutExpired:
            # The flow owns a server subprocess; terminate the whole owned tree.
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               capture_output=True, timeout=10,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)
            raise RuntimeError('Prefect exceeded 240 seconds; inspect prefect.log') from None
    output = (workdir / 'prefect.log').read_text('utf-8', errors='replace')
    report = json.loads(report_path.read_text('utf-8')) if report_path.exists() else None
    validate_run(returncode, output, report)
    return report


def child_check(example: Path, workdir: Path) -> None:
    import runpy
    import time
    from importlib.metadata import version
    from urllib.parse import urlsplit
    from uuid import uuid4

    import httpx
    from prefect.client.orchestration import get_client
    from prefect.client.schemas.filters import FlowRunFilter, FlowRunFilterId
    from prefect.events import emit_event
    from prefect.events.worker import EventsWorker
    from prefect.settings import PREFECT_API_URL
    from prefect.testing.utilities import prefect_test_harness
    from pilon.runtime import LocalRuntime

    if 'PREFECT_API_URL' in os.environ:
        raise RuntimeError('Isolated check must leave PREFECT_API_URL unset')
    loaded = runpy.run_path(str(example))
    database = workdir / 'flow.sqlite'
    marker_id = None
    tasks = []
    with prefect_test_harness(server_startup_timeout=120):
        api_url = PREFECT_API_URL.value()
        if urlsplit(api_url).hostname not in {'127.0.0.1', 'localhost'}:
            raise RuntimeError('Release check requires a local Prefect server')
        states = [loaded['demo'](str(database), return_state=True) for _ in range(2)]
        assert all(state.is_completed() for state in states)
        for state in states:
            result = state.result()
            assert result['decision'] == 'present' and result['value'] == '16-inch'
        flow_ids = [state.state_details.flow_run_id for state in states]
        event = emit_event('pilon.release.verified',
                           resource={'prefect.resource.id': f'pilon.release.{uuid4()}'})
        assert event is not None, 'Events must remain enabled'
        marker_id = str(event.id)
        # Flush while the server is alive. Drain never substitutes for checking
        # receipt: the error path can return from a drain with events lost.
        EventsWorker.drain_all()
        deadline = time.monotonic() + 45
        marker_received = False
        with get_client(sync_client=True) as client, httpx.Client(timeout=5, trust_env=False) as http:
            while time.monotonic() < deadline:
                tasks = client.read_task_runs(flow_run_filter=FlowRunFilter(id=FlowRunFilterId(any_=flow_ids)))
                response = http.post(api_url.rstrip('/') + '/events/filter',
                                     json={'filter': {'id': {'id': [marker_id]}}, 'limit': 10})
                response.raise_for_status()
                marker_received = any(str(item['id']) == marker_id for item in response.json()['events'])
                if marker_received and len(tasks) == 4 and all(t.state.is_completed() for t in tasks):
                    break
                time.sleep(0.25)
        assert marker_received, 'The emitted marker was never received by the server'
        assert len(tasks) == 4 and all(t.state.is_completed() for t in tasks), 'Task events were lost'
        with LocalRuntime(database) as runtime:
            task, = runtime.list_tasks()
            assert task['status'] == 'SUCCEEDED' and task['attempt_count'] == 1
    report = dict(status='passed', completed_flows=len(states), completed_tasks=len(tasks),
                  marker_received=marker_received, marker_id=marker_id,
                  extractor_attempts=task['attempt_count'], prefect_version=version('prefect'),
                  python=sys.version.split()[0], event_delivery='verified', analytics_enabled=False)
    (workdir / 'prefect-result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--example', type=Path, default=Path('examples/prefect_flow.py'))
    parser.add_argument('--workdir', type=Path, default=Path('runtime/prefect-check'))
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        child_check(args.example.resolve(), args.workdir.resolve())
    else:
        print(json.dumps(run_check(args.example, args.workdir), indent=2))


if __name__ == '__main__':
    main()
