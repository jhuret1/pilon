import ast
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap
import tomllib

import pytest

from pilon.sdk import Evidence, ExtractionResult, FactContract, Signal
from pilon.testing import ExtractorCase, verify_extractor_v1

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "pilon-ext-demo"


@pytest.fixture
def demo():
    spec = importlib.util.spec_from_file_location("fixture_demo", DEMO / "src/pilon_ext_demo/__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.DemoExtractor


def source(text="Laptop size: 16-inch", **updates):
    return Signal(**{"id": "record-1", "namespace": "shop", "source": "fixture", "category": "laptops",
                     "role": "catalog", "product_id": "p1", "variant_id": "v1", "text": text, **updates})


def fact(**updates):
    return FactContract(**{"key": "laptop_size", "definition": "Literal laptop size", "category": "laptops",
                           "aliases": ("Laptop size",), **updates})


class Abstainer:
    def extract(self, signal, fact):
        return ExtractionResult(fact_key=fact.key)


def test_contract_report_is_versioned_json_and_does_not_claim_quality():
    report = verify_extractor_v1(Abstainer)
    assert report.passed and not report.failures
    payload = json.loads(json.dumps(report.to_dict()))
    assert payload["contract_version"] == "1.0"
    assert payload["suite"] == "pilon.extractor.v1"
    assert payload["suite_version"] == "1.0"
    assert payload["semantic_status"] == "not_evaluated"
    assert payload["passed"] is True


def test_default_and_external_cases_support_repeated_facts(demo):
    assert verify_extractor_v1(demo).passed
    calls = []

    class Recording(Abstainer):
        def extract(self, signal, fact):
            calls.append((id(signal), fact.key))
            return super().extract(signal, fact)

    same = fact()
    other = fact(key="other", aliases=("Other",))
    report = verify_extractor_v1(Recording, [ExtractorCase("external", source(), (same, other, same))])
    assert report.passed
    assert [key for _, key in calls] == ["laptop_size"] * 2 + ["other"] * 2 + ["laptop_size"] * 2
    assert len({identity for identity, _ in calls}) == 1


def test_nondeterminism_is_not_mislabeled_as_contract_failure(demo):
    class Alternating:
        count = 0

        def extract(self, signal, fact):
            self.count += 1
            if self.count % 2:
                return ExtractionResult(fact_key=fact.key)
            return demo().extract(signal, fact)

    assert verify_extractor_v1(Alternating).passed


@pytest.mark.parametrize("factory", [lambda: object(), lambda: None, lambda: 1 / 0])
def test_bad_factory_returns_explicit_failure(factory):
    report = verify_extractor_v1(factory)
    assert not report.passed
    assert report.failures[0].name == "factory"


@pytest.mark.parametrize("cases", [[], [object()], [ExtractorCase("empty", source(), ())],
                                  [ExtractorCase("category", source(), (fact(category="other"),))]])
def test_empty_or_invalid_cases_never_pass(cases):
    assert not verify_extractor_v1(Abstainer, cases).passed


@pytest.mark.parametrize("kind", ["exception", "none", "dictionary", "wrong-fact", "forged-decision",
                                 "wrong-hash", "wrong-offset", "wrong-owner", "wrong-namespace",
                                 "wrong-source", "wrong-record", "outside-domain", "demand-claim"])
def test_bad_plugins_fail_with_explicit_checks(kind):
    signal = source(role="demand" if kind == "demand-claim" else "catalog")
    contract = fact(values=("16-inch",))

    class Bad:
        def extract(self, signal, fact):
            if kind == "exception":
                raise RuntimeError("secret-source-payload")
            if kind == "none":
                return None
            if kind == "dictionary":
                return {"fact_key": fact.key}
            if kind == "wrong-fact":
                return ExtractionResult(fact_key="another-fact")
            if kind == "forged-decision":
                return ExtractionResult.model_construct(fact_key=fact.key, decision="bogus")
            proof = Evidence.from_span(signal, 0, len(signal.text))
            updates = {"wrong-hash": {"document_hash": "0" * 64},
                       "wrong-offset": {"start": 1, "end": len(signal.text) + 1},
                       "wrong-owner": {"product_id": "other"},
                       "wrong-namespace": {"namespace": "other"},
                       "wrong-source": {"source": "other"},
                       "wrong-record": {"record_id": "other"}}.get(kind)
            if updates:
                proof = Evidence.from_dict({**proof.model_dump(mode="json"), **updates})
            return ExtractionResult(fact_key=fact.key, decision="present", evidence=(proof,),
                                    value="17-inch" if kind == "outside-domain" else "16-inch")

    report = verify_extractor_v1(Bad, [ExtractorCase("bad", signal, (contract,))])
    assert not report.passed
    assert any(c.name.endswith("/result") or c.name.endswith("/call") for c in report.failures)
    assert "secret-source-payload" not in json.dumps(report.to_dict())


@pytest.mark.parametrize("field", ["text", "context", "namespace", "fact"])
def test_forced_source_or_fact_mutation_detected_without_mutating_caller(field):
    signal, contract = source(), fact()
    before = signal.model_dump(), contract.model_dump()

    class Mutator(Abstainer):
        def extract(self, signal, fact):
            if field == "fact":
                object.__setattr__(fact, "definition", "changed")
            else:
                object.__setattr__(signal, field, "changed")
            return super().extract(signal, fact)

    report = verify_extractor_v1(Mutator, [ExtractorCase("mutation", signal, (contract,))])
    assert not report.passed
    assert any(c.name.endswith("unchanged-inputs") for c in report.failures)
    assert (signal.model_dump(), contract.model_dump()) == before


def test_normal_assignment_to_inputs_is_rejected():
    class Prober(Abstainer):
        def extract(self, signal, fact):
            with pytest.raises(Exception):
                signal.text = "changed"
            with pytest.raises(Exception):
                fact.aliases += ("changed",)
            return super().extract(signal, fact)
    assert verify_extractor_v1(Prober).passed


@pytest.mark.parametrize("text,decision,value,count", [
    ("Laptop size: 16-inch", "present", "16-inch", 1),
    ("No Laptop size: 16-inch", "absent", "16-inch", 1),
    ("Écran 🖥️\r\nLaptop size: 16-inch\r\nLaptop size: 16-inch", "present", "16-inch", 2),
    ("Laptop size: 16-inch\nNo Laptop size: 16-inch", "conflict", None, 2),
    ("Laptop size: 16-inch\nLaptop size: 14-inch", "conflict", None, 2),
    ("", "unknown", None, 0), ("Color: blue", "unknown", None, 0),
    ("Laptop size: ", "unknown", None, 0), ("Laptop size:   ", "unknown", None, 0),
    ("I need Laptop size: 16-inch", "unknown", None, 0),
    ("No Laptop size?", "unknown", None, 0),
    ("laptop size: 16-inch", "unknown", None, 0),
])
def test_demo_semantics_are_explicitly_fixture_specific(demo, text, decision, value, count):
    signal, contract = source(text), fact()
    result = demo().extract(signal, contract)
    assert (result.decision, result.value, len(result.evidence)) == (decision, value, count)
    assert result.semantic_status == "not_independently_verified"
    assert result.verify(signal, contract) == result
    for proof in result.evidence:
        assert signal.text[proof.start:proof.end] == proof.quote
        assert proof.document_hash == signal.document_hash


def test_demo_requires_explicit_alias_and_respects_domain_and_role(demo):
    extractor = demo()
    assert extractor.extract(source(), fact(aliases=())).decision == "unknown"
    assert extractor.extract(source(), fact(values=("14-inch",))).decision == "unknown"
    assert extractor.extract(source("Laptop size: 16"), fact(values=(16,))).decision == "unknown"
    assert extractor.extract(source(role="demand"), fact()).decision == "unknown"
    assert extractor.extract(source(role="external"), fact()).decision == "unknown"
    signal = source("Size (in.): 16-inch")
    assert extractor.extract(signal, fact(aliases=("Size (in.)",))).value == "16-inch"


def test_demo_package_depends_only_on_public_sdk_and_standard_library():
    metadata = tomllib.loads((DEMO / "pyproject.toml").read_text("utf-8"))
    assert metadata["project"]["dependencies"] == ["pilon-discovery>=0.4.0a1,<0.5"]
    assert metadata["project"]["entry-points"]["pilon.plugins"]["demo_extractor"] == "pilon_ext_demo:DemoExtractor"
    for path in (DEMO / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            modules = ([node.module] if isinstance(node, ast.ImportFrom) else
                       [a.name for a in node.names] if isinstance(node, ast.Import) else [])
            for module in modules:
                assert module == "pilon.sdk" or module.split(".")[0] in sys.stdlib_module_names


def test_demo_wheel_installation_discovers_and_executes_outside_source_tree(tmp_path):
    """Install the real independent wheel; main packaging CI tests the base wheel.

    The subprocess uses the test runner's installed PILON SDK and build tools,
    while the demo itself must come from its wheel installed in a fresh target.
    No registry resolution or network access is needed.
    """
    pytest.importorskip("setuptools")
    pytest.importorskip("wheel")
    project = tmp_path / "plugin-source"
    shutil.copytree(DEMO, project, ignore=shutil.ignore_patterns(
        "__pycache__", "*.egg-info", "build", "dist", ".test-tmp"))
    wheelhouse = tmp_path / "wheels"
    env = {**os.environ, "PIP_NO_INDEX": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
           "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("PYTHONPATH", None)

    def run(args):
        completed = subprocess.run(args, cwd=tmp_path, env=env, text=True, capture_output=True, timeout=90)
        assert completed.returncode == 0, completed.stdout + completed.stderr
        return completed.stdout

    run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--no-index",
         "--wheel-dir", str(wheelhouse), str(project)])
    wheel, = wheelhouse.glob("pilon_ext_demo-*.whl")
    installed = tmp_path / "installed"
    run([sys.executable, "-m", "pip", "install", "--no-deps", "--no-index", "--target", str(installed), str(wheel)])
    # Delete the build source: imports cannot accidentally use it.
    shutil.rmtree(project)
    bootstrap = "import sys; sys.path.insert(0, sys.argv[1]); "
    output = run([sys.executable, "-I", "-c", bootstrap + textwrap.dedent("""
        import json
        import sys
        from pathlib import Path
        import pilon_ext_demo
        from pilon.sdk import Signal, FactContract, list_plugins, load_plugin
        from pilon.testing import verify_extractor_v1
        assert Path(pilon_ext_demo.__file__).is_relative_to(Path(sys.argv[1]))
        info, = [p for p in list_plugins() if p.name == 'demo_extractor']
        assert info.distribution == 'pilon-ext-demo'
        factory = load_plugin('demo_extractor')
        assert isinstance(factory, type)
        assert factory is pilon_ext_demo.DemoExtractor
        report = verify_extractor_v1(factory)
        assert report.passed, report.to_dict()
        source = Signal(id='installed', source='fixture', category='laptops', role='catalog',
                        product_id='p1', text='Laptop size: 16-inch')
        fact = FactContract(key='size', category='laptops', definition='Literal size', aliases=('Laptop size',))
        result = factory().extract(source, fact).verify(source, fact)
        assert result.value == '16-inch' and result.evidence[0].start == 0
        print(json.dumps({'installed': True, 'contract': report.passed}))
    """), str(installed)])
    assert json.loads(output) == {"installed": True, "contract": True}
    fixture = json.loads(run([sys.executable, "-I", "-c", bootstrap +
                              "import runpy; runpy.run_module('pilon_ext_demo', run_name='__main__')", str(installed)]))
    assert fixture["decision"] == "present" and fixture["value"] == "16-inch"
