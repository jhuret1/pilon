"""Failure-path coverage for release checks; installed demo acceptance runs in CI."""

import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time
import venv
from zipfile import ZipFile

import pytest


ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wheel = load_script("check_wheel")
quickstart = load_script("check_quickstart")
PROJECT = {"name": "pilon-discovery", "version": "0.4.0a2"}


@pytest.mark.parametrize("name", [
    "../private.txt", "/etc/private.txt", "C:/private.txt", r"pilon\..\private.txt",
    "pilon/runtime/session.json", "pilon/.env.local", "pilon/.venv-extra/pyvenv.cfg",
    "pilon/__pycache__/module.pyc", "pilon/.aws/credentials", "pilon/cache.sqlite-wal",
    "pilon/cache.db-shm", "pilon/key.pem", "examples/pilon-ext-demo/build/lib/demo.py",
    "pilon/Runtime/session.json", "pilon/private.PARQUET",
])
def test_archive_guard_rejects_unsafe_or_generated_members(name):
    with pytest.raises(AssertionError):
        wheel.check_member(name)


def sdist(tmp_path, *, omit=None, extra=None, symlink=False):
    archive_path = tmp_path / "pilon_discovery-0.4.0a2.tar.gz"
    names = (wheel.REQUIRED_SOURCE_FILES
             | {"src/" + name for name in wheel.REQUIRED_PACKAGE_FILES}) - {omit}
    contents = {name: b"" for name in names}
    contents["PKG-INFO"] = b"Name: pilon-discovery\nVersion: 0.4.0a2\n"
    if extra:
        contents[extra] = b""
    with tarfile.open(archive_path, "w:gz") as archive:
        for name, content in contents.items():
            member = tarfile.TarInfo("pilon_discovery-0.4.0a2/" + name)
            if name == extra and symlink:
                member.type = tarfile.SYMTYPE
                member.linkname = "../../outside"
            else:
                member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    return archive_path


def test_sdist_requires_standalone_examples_and_release_checks(tmp_path):
    wheel.check_sdist(sdist(tmp_path), PROJECT)


@pytest.mark.parametrize("omitted", [
    "examples/prefect_flow.py", "examples/pilon-ext-demo/pyproject.toml",
    "examples/pilon-ext-demo/src/pilon_ext_demo/__init__.py",
    "scripts/check_quickstart.py", "scripts/check_prefect.py",
    "src/pilon/loop/ui/onboarding.css",
])
def test_incomplete_sdist_fails(tmp_path, omitted):
    with pytest.raises(AssertionError, match="Missing sdist files"):
        wheel.check_sdist(sdist(tmp_path, omit=omitted), PROJECT)


@pytest.mark.parametrize("extra", [
    "runtime/report.json", "examples/pilon-ext-demo/src/pilon_ext_demo.egg-info/PKG-INFO",
])
def test_sdist_rejects_generated_example_or_runtime_files(tmp_path, extra):
    with pytest.raises(AssertionError):
        wheel.check_sdist(sdist(tmp_path, extra=extra), PROJECT)


def test_sdist_rejects_links_even_when_name_is_allowed(tmp_path):
    with pytest.raises(AssertionError, match="Non-regular"):
        wheel.check_sdist(sdist(tmp_path, extra="docs/link", symlink=True), PROJECT)


def test_wheel_requires_installed_quickstart_stylesheet(tmp_path):
    path = tmp_path / "incomplete.whl"
    with ZipFile(path, "w") as archive:
        for name in wheel.REQUIRED_PACKAGE_FILES - {"pilon/loop/ui/onboarding.css"}:
            archive.writestr(name, "")
    with pytest.raises(AssertionError, match="onboarding.css"):
        wheel.check_wheel(path, PROJECT)


def test_artifact_selection_ignores_stale_versions(tmp_path):
    for version in ("0.4.0a1", "0.4.0a2"):
        (tmp_path / f"pilon_discovery-{version}-py3-none-any.whl").touch()
        (tmp_path / f"pilon_discovery-{version}.tar.gz").touch()
    assert wheel.find_wheel(tmp_path, PROJECT).name == "pilon_discovery-0.4.0a2-py3-none-any.whl"
    assert wheel.find_sdist(tmp_path, PROJECT).name == "pilon_discovery-0.4.0a2.tar.gz"


def test_quickstart_rejects_working_inside_checkout():
    with pytest.raises(ValueError, match="outside the checkout"):
        quickstart.check_quickstart(sys.executable, ROOT)


def test_quickstart_keeps_virtual_environment_interpreter_identity(tmp_path):
    environment = tmp_path / 'consumer-venv'
    venv.EnvBuilder(with_pip=False, symlinks=os.name != 'nt').create(environment)
    python = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    executable = quickstart.installed_interpreter(python)
    result = subprocess.run([executable, '-I', '-c', 'import sys; print(sys.prefix)'],
                            capture_output=True, text=True, check=True, timeout=15)
    assert Path(result.stdout.strip()).resolve() == environment.resolve()


def test_quickstart_rejects_missing_interpreter(tmp_path):
    with pytest.raises(FileNotFoundError):
        quickstart.installed_interpreter(tmp_path / 'missing-python')


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_quickstart_rejects_unbounded_or_invalid_timeout(timeout):
    with pytest.raises(ValueError, match="positive and finite"):
        quickstart.check_quickstart(sys.executable, ROOT, timeout=timeout)


def child(command, output):
    hidden = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    return subprocess.Popen([sys.executable, "-I", "-c", command], stdin=subprocess.DEVNULL,
                            stdout=output, stderr=subprocess.STDOUT, **hidden)


def test_quickstart_timeout_can_stop_and_reap_an_unready_child(tmp_path):
    log = tmp_path / "startup.log"
    with log.open("wb") as output:
        process = child("import time; time.sleep(60)", output)
        try:
            with pytest.raises(TimeoutError):
                quickstart._ready_port(process, log, time.monotonic() + 0.1)
        finally:
            quickstart._stop(process)
    assert process.poll() is not None
    # On Windows, an orphaned venv child would still hold this file open.
    log.unlink()


def test_quickstart_reports_child_exit_before_readiness(tmp_path):
    log = tmp_path / "startup.log"
    with log.open("wb") as output:
        process = child("raise SystemExit(17)", output)
        try:
            process.wait(timeout=5)
            with pytest.raises(RuntimeError, match="before readiness: 17"):
                quickstart._ready_port(process, log, time.monotonic() + 1)
        finally:
            quickstart._stop(process, timeout=1)


def test_quickstart_uses_announced_port_and_forces_unresponsive_child_to_stop(tmp_path):
    log = tmp_path / "startup.log"
    command = ("import signal,time; signal.signal(signal.SIGINT, signal.SIG_IGN); "
               "print('PILON background cockpit: http://127.0.0.1:32123/', flush=True); "
               "time.sleep(60)")
    with log.open("wb") as output:
        process = child(command, output)
        try:
            port = quickstart._ready_port(process, log, time.monotonic() + 5)
            assert port == 32123
        finally:
            quickstart._stop(process, timeout=5 if os.name == "nt" else 0.1)
    assert process.poll() is not None
    log.unlink()
