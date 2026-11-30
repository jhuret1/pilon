"""Validate release wheel/sdist contents, metadata and offline demo resources.

Usage: python scripts/check_wheel.py runtime/release-dist
Directories must contain the current wheel and sdist; old versions are ignored.
An explicit wheel or sdist filename checks only that artifact.
"""

import argparse
import ast
import configparser
from email.parser import Parser
from pathlib import Path, PurePosixPath
import tarfile
import tomllib
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
REQUIRED_PACKAGE_FILES = {
    "pilon/__init__.py", "pilon/__main__.py", "pilon/py.typed", "pilon/sdk.py",
    "pilon/runtime.py", "pilon/web.py", "pilon/inspect_cli.py",
    "pilon/net.py", "pilon/testing.py",
    "pilon/facets/example/model.json", "pilon/facets/example/signals.jsonl",
    "pilon/facets/report.py", "pilon/app.py", "pilon/cli.py",
    "pilon/loop/ui/benchmark.html", "pilon/loop/ui/benchmark.css",
    "pilon/loop/ui/benchmark.js", "pilon/loop/ui/onboarding.css",
}
REQUIRED_SOURCE_FILES = {
    "LICENSE", "README.md", "pyproject.toml", "MANIFEST.in", "PKG-INFO",
    "examples/prefect_flow.py", "examples/pilon-ext-demo/README.md",
    "examples/pilon-ext-demo/pyproject.toml",
    "examples/pilon-ext-demo/src/pilon_ext_demo/__init__.py",
    "examples/pilon-ext-demo/src/pilon_ext_demo/__main__.py",
    "scripts/check_wheel.py", "scripts/check_sdk_install.py",
    "scripts/check_quickstart.py", "scripts/check_prefect.py", "scripts/check_release.py",
    "scripts/check_meilisearch.py", "docs/architecture.md", "docs/integrations.md",
    "docs/adapter-quickstart.md", "examples/meilisearch/read_snapshot.py",
    "configs/benchmark-meilisearch.json", "examples/meilisearch/README.md",
    "examples/langchain/README.md", "examples/langchain/offline_demo.py",
}


def check_member(name: str) -> None:
    """Reject unsafe paths and generated/private material in either artifact."""
    path = PurePosixPath(name)
    parts = [part.lower() for part in path.parts]
    assert parts and not path.is_absolute() and ".." not in parts, name
    assert "\\" not in name and ":" not in name, name
    forbidden = {"runtime", "data", "build", "dist", "node_modules", "__pycache__",
                 ".git", ".aws", ".codex", ".agents", ".ssh", ".pytest_cache",
                 ".ruff_cache", ".mypy_cache", "site-packages"}
    assert not forbidden.intersection(parts), name
    assert not any(part.startswith((".env", ".venv")) for part in parts), name
    assert parts[-1] not in {"credentials", "credentials.json", "id_rsa", "id_ed25519"}, name
    suffixes = {".sqlite", ".sqlite3", ".db", ".sqlite-wal", ".sqlite-shm", ".db-wal",
                ".db-shm", ".parquet", ".npz", ".pyc", ".pyo", ".log",
                ".pem", ".key", ".p12", ".pfx"}
    assert not suffixes.intersection(PurePosixPath(name.lower()).suffixes), name


def find_sdist(path: Path, project: dict) -> Path:
    if path.is_file():
        return path.resolve()
    stem = project["name"].replace("-", "_")
    matches = list(path.glob(f"{stem}-{project['version']}.tar.gz"))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one {stem} {project['version']} sdist in {path}")
    return matches[0].resolve()


def check_sdist(sdist: Path, project: dict) -> None:
    prefix = f"{project['name'].replace('-', '_')}-{project['version']}"
    with tarfile.open(sdist, "r:gz") as archive:
        members = archive.getmembers()
        names = [member.name for member in members]
        assert len(names) == len(set(names)), "Duplicate sdist members"
        files = {}
        for member in members:
            check_member(member.name)
            parts = PurePosixPath(member.name).parts
            assert parts[0] == prefix, f"Unexpected sdist root: {member.name}"
            assert member.isfile() or member.isdir(), f"Non-regular sdist member: {member.name}"
            name = PurePosixPath(*parts[1:]).as_posix()
            if any(part.endswith(".egg-info") for part in parts):
                assert name.startswith(f"src/{project['name'].replace('-', '_')}.egg-info/") or (
                    member.isdir() and name == f"src/{project['name'].replace('-', '_')}.egg-info"
                ), f"Generated example metadata: {member.name}"
            if member.isfile():
                files[name] = member
        required = REQUIRED_SOURCE_FILES | {"src/" + name for name in REQUIRED_PACKAGE_FILES}
        assert required <= files.keys(), f"Missing sdist files: {required - files.keys()}"
        for name in files:
            if name.endswith(".py"):
                compile(archive.extractfile(files[name]).read(), name, "exec")
        metadata = Parser().parsestr(archive.extractfile(files["PKG-INFO"]).read().decode("utf-8"))
        assert metadata["Name"] == project["name"]
        assert metadata["Version"] == project["version"]
    print(f"Verified {sdist.name}: standalone examples, release checkers and clean source manifest.")


def find_wheel(path: Path, project: dict) -> Path:
    if path.is_file():
        return path.resolve()
    stem = project["name"].replace("-", "_")
    matches = list(path.glob(f"{stem}-{project['version']}-*.whl"))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one {stem} {project['version']} wheel in {path}")
    return matches[0].resolve()


def check_wheel(wheel: Path, project: dict) -> None:
    with ZipFile(wheel) as archive:
        names = set(archive.namelist())
        assert len(names) == len(archive.namelist()), "Duplicate wheel members"
        assert REQUIRED_PACKAGE_FILES <= names, f"Missing package files: {REQUIRED_PACKAGE_FILES - names}"
        source = ROOT / "src"
        modules = {p.relative_to(source).as_posix() for p in (source / "pilon").rglob("*.py")}
        packaged = {n for n in names if n.startswith("pilon/") and n.endswith(".py")}
        assert packaged == modules, f"Unexpected module differences: {packaged ^ modules}"
        for name in names:
            check_member(name)
            top = PurePosixPath(name).parts[0]
            metadata_dir = f"{project['name'].replace('-', '_')}-{project['version']}.dist-info"
            assert top in {"pilon", metadata_dir}, f"Unexpected wheel content: {name}"
        for name in packaged:
            compile(archive.read(name), name, "exec")
        metadata_name, = (n for n in names if n.endswith(".dist-info/METADATA"))
        metadata = Parser().parsestr(archive.read(metadata_name).decode("utf-8"))
        assert metadata["Name"] == project["name"] == "pilon-discovery"
        assert metadata["Version"] == project["version"]
        assert metadata["Requires-Python"] == project["requires-python"]
        requirements = metadata.get_all("Requires-Dist", [])
        core = [r for r in requirements if ";" not in r]
        assert len(core) == 1 and core[0].startswith("pydantic"), core
        assert ">=2.10" in core[0] and "<3" in core[0], core
        assert set(metadata.get_all("Provides-Extra", [])) == set(project["optional-dependencies"])
        assert not any("sqlalchemy" in r.lower() for r in requirements)
        entrypoints = configparser.ConfigParser()
        prefix = metadata_name.rsplit("/", 1)[0]
        entrypoints.read_string(archive.read(prefix + "/entry_points.txt").decode("utf-8"))
        assert dict(entrypoints["console_scripts"]) == project["scripts"]
        module = ast.parse(archive.read("pilon/__init__.py"))
        versions = [node.value.value for node in module.body
                    if isinstance(node, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets)]
        assert versions == [project["version"]]
    print(f"Verified {wheel.name}: SDK, typing marker, extras, entry points and demo resources.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", nargs="?", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    if args.wheel.is_file() and args.wheel.name.endswith(".tar.gz"):
        check_sdist(args.wheel, project)
    else:
        check_wheel(find_wheel(args.wheel, project), project)
        if args.wheel.is_dir():
            check_sdist(find_sdist(args.wheel, project), project)


if __name__ == "__main__":
    main()
