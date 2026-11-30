"""Offline extractor contract checks, deliberately not a semantic benchmark.

A passing report means that the exercised calls respected the v1 contracts.
It does not establish accuracy, completeness, determinism, or semantic entailment.
Plugins execute as trusted Python code; this helper is not a security sandbox.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from typing import Callable, Iterable

from .sdk import Evidence, ExtractionResult, FactContract, Signal

__all__ = ["ExtractorCase", "ConformanceCheck", "ConformanceReport", "verify_extractor_v1"]


@dataclass(frozen=True)
class ExtractorCase:
    """One unchanged source, with facts exercised in order (duplicates allowed)."""

    name: str
    signal: Signal
    facts: tuple[FactContract, ...]


@dataclass(frozen=True)
class ConformanceCheck:
    name: str
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class ConformanceReport:
    checks: tuple[ConformanceCheck, ...]
    contract_version: str = "1.0"
    suite: str = "pilon.extractor.v1"
    suite_version: str = "1.0"
    semantic_status: str = "not_evaluated"

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(check.passed for check in self.checks)

    @property
    def failures(self) -> tuple[ConformanceCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)

    def to_dict(self) -> dict:
        return {**asdict(self), "checks": [asdict(c) for c in self.checks], "passed": self.passed}


def _default_cases() -> tuple[ExtractorCase, ...]:
    size = FactContract(key="laptop_size", definition="Literal labelled laptop size",
                        category="laptops", aliases=("Laptop size",))
    color = FactContract(key="color", definition="Literal labelled color",
                         category="laptops", aliases=("Color",))
    fixtures = (
        ("label", "Laptop size: 16-inch", "catalog"),
        ("unicode-repeated", "Écran 🖥️\r\nLaptop size: 16-inch\r\nLaptop size: 16-inch", "catalog"),
        ("negative-label", "No Laptop size: 16-inch", "catalog"),
        ("empty", "", "catalog"),
        ("missing", "Color: blue", "catalog"),
        ("demand", "I need Laptop size: 16-inch", "demand"),
        ("external", "Laptop size: 16-inch", "external"),
    )
    return tuple(ExtractorCase(name, Signal(
        id=name, namespace="conformance", source="fixture", category="laptops",
        role=role, text=text, product_id="fixture-product", variant_id="fixture-variant",
        context="Contract fixture; no semantic score is implied."), (size, color, size))
        for name, text, role in fixtures)


def _frozen(model, field: str) -> bool:
    """Probe a disposable copy, never the source handed to the plugin."""
    probe = deepcopy(model)
    try:
        setattr(probe, field, getattr(probe, field))
    except Exception:
        return True
    return False


def verify_extractor_v1(
    factory: Callable[[], object], cases: Iterable[ExtractorCase] | None = None,
) -> ConformanceReport:
    """Instantiate once; check each fact twice on the same immutable inputs.

    Custom cases replace the defaults. No expected values are inferred, including
    for default label/negative/empty fixtures. Valid ``unknown`` results pass.
    Repeated calls need not agree: this is not a determinism or quality test.
    Failures are collected, including factory/call exceptions and forged models.
    Exception payloads are omitted because plugins may include source secrets.
    Caller-owned inputs are copied before any plugin code receives them.
    """
    checks: list[ConformanceCheck] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        checks.append(ConformanceCheck(name, passed, "" if passed else detail))

    try:
        extractor = factory()
        extract = getattr(extractor, "extract", None)
        if not callable(extract):
            raise TypeError("Missing extract method")
    except Exception:
        check("factory", False, "Factory must return an object with callable extract(signal, fact).")
        return ConformanceReport(tuple(checks))
    check("factory", True)
    try:
        selected = tuple(_default_cases() if cases is None else cases)
    except Exception:
        check("cases", False, "Cases could not be enumerated.")
        return ConformanceReport(tuple(checks))
    check("cases", bool(selected), "At least one case is required; an empty suite cannot pass.")
    for index, case in enumerate(selected):
        prefix = f"case[{index}]"
        try:
            if not isinstance(case, ExtractorCase) or not case.name:
                raise ValueError("Invalid case")
            if not isinstance(case.signal, Signal) or type(case.facts) is not tuple or not case.facts:
                raise ValueError("Invalid source/facts")
            signal = Signal.from_dict(case.signal.model_dump(mode="json"))
            facts = tuple(FactContract.from_dict(f.model_dump(mode="json")) for f in case.facts)
            if any(not isinstance(f, FactContract) for f in case.facts):
                raise ValueError("Invalid fact type")
            if any(f.category != signal.category for f in facts):
                raise ValueError("Category mismatch")
            source_before = signal.model_dump(mode="json")
            source_hashes = (signal.document_hash, signal.context_hash)
        except Exception:
            check(f"{prefix}/input", False, "Expected a v1 source and a nonempty tuple of matching v1 facts.")
            continue
        check(f"{prefix}/input", True)
        check(f"{prefix}/immutable-source", _frozen(signal, "text"), "Source must reject assignment.")
        for fact_index, fact in enumerate(facts):
            name = f"{prefix}/fact[{fact_index}]"
            fact_before = fact.model_dump(mode="json")
            check(f"{name}/immutable-fact", _frozen(fact, "key") and
                  type(fact.values) is tuple and type(fact.aliases) is tuple,
                  "Fact must be immutable, including domain values and aliases.")
            for repetition in range(2):
                call_name = f"{name}/call[{repetition}]"
                result = None
                try:
                    result = extract(signal, fact)
                    check(f"{call_name}/call", True)
                except Exception:
                    check(f"{call_name}/call", False, "extract raised an exception.")
                try:
                    unchanged = (signal.model_dump(mode="json") == source_before and
                                 (signal.document_hash, signal.context_hash) == source_hashes and
                                 fact.model_dump(mode="json") == fact_before)
                except Exception:
                    unchanged = False
                check(f"{call_name}/unchanged-inputs", unchanged, "Extractor mutated its source or fact.")
                if not unchanged:
                    # Preserve a clean reference for verification and later calls.
                    signal = Signal.from_dict(source_before)
                    fact = FactContract.from_dict(fact_before)
                if result is None:
                    # An exception already has a call failure; None is also invalid.
                    check(f"{call_name}/result", False, "Expected an ExtractionResult instance.")
                    continue
                try:
                    if not isinstance(result, ExtractionResult):
                        raise TypeError("Wrong result type")
                    # Invoke base implementations: a subclass cannot bypass checks
                    # by overriding verify() or model_dump().
                    verified = ExtractionResult.from_dict(ExtractionResult.model_dump(result, mode="json"))
                    verified.verify(signal, fact)
                    for proof in verified.evidence:
                        Evidence.verify(proof, signal)
                except Exception:
                    check(f"{call_name}/result", False,
                          "Result violates v1 shape, fact/domain/role, or evidence identity/hash/offset rules.")
                else:
                    check(f"{call_name}/result", True)
    return ConformanceReport(tuple(checks))
