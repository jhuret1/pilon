"""Structural extension interfaces; runtime_checkable is not semantic validation."""
from typing import Iterable, Protocol, runtime_checkable
from .contracts import CandidateFacet, ExtractionResult, FactContract, Scalar, Signal


@runtime_checkable
class Connector(Protocol):
    def read(self, *, cursor: str | None = None) -> Iterable[Signal]: ...


@runtime_checkable
class Extractor(Protocol):
    def extract(self, signal: Signal, fact: FactContract) -> ExtractionResult: ...


@runtime_checkable
class Normalizer(Protocol):
    def normalize(self, value: Scalar, fact: FactContract) -> Scalar: ...


@runtime_checkable
class Exporter(Protocol):
    def prepare(self, candidates: tuple[CandidateFacet, ...], *, base_hash: str) -> dict: ...
    def publish(self, change: dict, *, idempotency_key: str) -> str: ...
