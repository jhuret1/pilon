"""Validate the current release wheel, including SDK and legacy demo resources.

Usage: python scripts/check_wheel.py runtime/release-dist
An explicit wheel filename is also accepted; unrelated old wheels are ignored.
"""

import argparse
import ast
import configparser
from email.parser import Parser
from pathlib import Path, PurePosixPath
import tomllib
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]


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
        required = {
            "pilon/__init__.py", "pilon/py.typed", "pilon/sdk.py",
            "pilon/runtime.py", "pilon/web.py", "pilon/inspect_cli.py",
            "pilon/net.py", "pilon/testing.py",
            "pilon/facets/example/model.json", "pilon/facets/example/signals.jsonl",
            "pilon/facets/report.py", "pilon/app.py", "pilon/cli.py",
            "pilon/loop/ui/benchmark.html", "pilon/loop/ui/benchmark.css",
            "pilon/loop/ui/benchmark.js",
        }
        assert required <= names, f"Missing package files: {required - names}"
        source = ROOT / "src"
        modules = {p.relative_to(source).as_posix() for p in (source / "pilon").rglob("*.py")}
        packaged = {n for n in names if n.startswith("pilon/") and n.endswith(".py")}
        assert packaged == modules, f"Unexpected module differences: {packaged ^ modules}"
        for name in names:
            parts = PurePosixPath(name).parts
            assert not PurePosixPath(name).is_absolute() and ".." not in parts, name
            assert not any(part in {"runtime", "data", ".venv", "__pycache__"} for part in parts), name
            assert not any(part.startswith(".env") for part in parts), name
            assert not any(suffix in {".sqlite", ".db", ".parquet", ".npz", ".pyc"}
                           for suffix in PurePosixPath(name).suffixes), name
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
    check_wheel(find_wheel(args.wheel, project), project)


if __name__ == "__main__":
    main()
