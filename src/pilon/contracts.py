"""Versioned SDK contracts. Offsets are Unicode code points, [start, end).

Source text is never normalized. Grounding establishes provenance, not entailment.
Only JSON scalars and immutable tuples enter these public models. Pydantic's
serialization is followed by explicit canonical JSON rules before hashing.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, field_validator, model_validator

CONTRACT_VERSION = "1.0"
Text = Annotated[StrictStr, Field(min_length=1, pattern=r"\S")]
Digest = Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]
Scalar = StrictStr | StrictBool | StrictInt | StrictFloat


def _json_value(value):
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if isinstance(value, dict):
        if any(type(k) is not str for k in value):
            raise ValueError("Canonical JSON requires string keys")
        return {k: _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Expected finite JSON values")


def canonical_json(value) -> str:
    text = json.dumps(_json_value(value), sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Text must contain valid Unicode scalars") from exc
    return text


def content_hash(value) -> str:
    """Hash canonical JSON. Use document_hash for raw source text."""
    return sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


class ContractModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True,
                              validate_default=True, allow_inf_nan=False,
                              revalidate_instances="always")
    contract_version: Literal["1.0"] = CONTRACT_VERSION

    @model_validator(mode="after")
    def valid_unicode(self):
        canonical_json(self.model_dump(mode="python"))
        return self

    @classmethod
    def from_dict(cls, value: dict) -> Self:
        if type(value) is not dict:
            raise ValueError("Expected a JSON object")
        # JSON arrays become tuples, without coercing strings/numbers/bools.
        return cls.model_validate_json(canonical_json(value), strict=True)

    @classmethod
    def from_json(cls, text: str) -> Self:
        return cls.from_dict(json.loads(text, object_pairs_hook=_pairs))

    def model_copy(self, *, update=None, deep=False):
        # Pydantic normally skips validation on copy(update=...). Public SDK
        # copies retain our invariants. All nested values are immutable already.
        return type(self).from_dict({**self.model_dump(mode="json"), **(update or {})})


class Signal(ContractModel):
    id: Text
    namespace: Text = "default"
    source: Text
    category: Text
    role: Literal["demand", "catalog", "external"]
    text: StrictStr
    product_id: Text | None = None
    variant_id: Text | None = None
    context: StrictStr = ""

    @model_validator(mode="after")
    def ownership(self):
        if (self.role == "catalog" or self.variant_id is not None) and not self.product_id:
            raise ValueError("Catalog/variant sources require a product_id")
        return self

    @property
    def document_hash(self) -> str:
        return sha256(self.text.encode("utf-8")).hexdigest()

    @property
    def context_hash(self) -> str:
        return content_hash(self.model_dump(mode="json", exclude={"text"}))


class FactContract(ContractModel):
    key: Text
    definition: Text
    category: Text
    values: tuple[Scalar, ...] = ()
    aliases: tuple[Text, ...] = ()
    cardinality: Literal["single", "multiple"] = "single"

    @field_validator("values", "aliases")
    @classmethod
    def unique(cls, value):
        if len({canonical_json(v) for v in value}) != len(value):
            raise ValueError("Duplicate domain values or aliases")
        return value

    @property
    def digest(self) -> str:
        return content_hash(self)


class Evidence(ContractModel):
    record_id: Text
    namespace: Text = "default"
    source: Text
    document_hash: Digest
    quote: Text
    start: Annotated[StrictInt, Field(ge=0)]
    end: Annotated[StrictInt, Field(gt=0)]
    product_id: Text | None = None
    variant_id: Text | None = None

    @model_validator(mode="after")
    def bounds(self):
        if self.start >= self.end or self.end - self.start != len(self.quote):
            raise ValueError("Offsets must match quote length in Unicode code points")
        if self.variant_id and not self.product_id:
            raise ValueError("Variant evidence requires a product")
        return self

    def verify(self, signal: Signal) -> Self:
        proof = Evidence.from_dict(self.model_dump(mode="json"))
        source = Signal.from_dict(signal.model_dump(mode="json"))
        if (proof.record_id, proof.namespace, proof.source, proof.product_id, proof.variant_id) != (
                source.id, source.namespace, source.source, source.product_id, source.variant_id):
            raise ValueError("Evidence source identity or ownership mismatch")
        if proof.document_hash != source.document_hash:
            raise ValueError("Evidence document hash mismatch")
        if proof.end > len(source.text) or source.text[proof.start:proof.end] != proof.quote:
            raise ValueError("Evidence quotation does not match the unchanged source")
        return proof

    @classmethod
    def from_span(cls, signal: Signal, start: int, end: int) -> Self:
        # Type checks happen before indexing (bool is otherwise an int in Python).
        if type(start) is not int or type(end) is not int:
            raise ValueError("Offsets must be integers")
        return cls(record_id=signal.id, namespace=signal.namespace, source=signal.source,
                   document_hash=signal.document_hash, product_id=signal.product_id,
                   variant_id=signal.variant_id, quote=signal.text[start:end],
                   start=start, end=end).verify(signal)


class ExtractionResult(ContractModel):
    fact_key: Text
    evidence: tuple[Evidence, ...] = ()
    value: Scalar | None = None
    decision: Literal["present", "absent", "unknown", "conflict"] = "unknown"
    semantic_status: Literal["not_independently_verified"] = "not_independently_verified"

    @model_validator(mode="after")
    def claim(self):
        if self.decision in ("present", "absent") and (self.value is None or not self.evidence):
            raise ValueError("A claim requires a value and source evidence")
        if self.decision in ("unknown", "conflict") and self.value is not None:
            raise ValueError("Unknown/conflicting results cannot assign a value")
        if isinstance(self.value, str) and not self.value.strip():
            raise ValueError("Empty values are not product claims")
        if self.decision == "conflict" and len(self.evidence) < 2:
            raise ValueError("A conflict requires at least two citations")
        if len({content_hash(p) for p in self.evidence}) != len(self.evidence):
            raise ValueError("Duplicate evidence")
        return self

    def verify(self, signal: Signal, fact: FactContract) -> Self:
        result = ExtractionResult.from_dict(self.model_dump(mode="json"))
        signal = Signal.from_dict(signal.model_dump(mode="json"))
        fact = FactContract.from_dict(fact.model_dump(mode="json"))
        if result.fact_key != fact.key or signal.category != fact.category:
            raise ValueError("Fact or category mismatch")
        if result.decision in ("present", "absent", "conflict") and signal.role != "catalog":
            raise ValueError("Only catalog sources can assign product facts")
        if result.value is not None and fact.values and canonical_json(result.value) not in {
                canonical_json(v) for v in fact.values}:
            raise ValueError("Value outside the fact contract")
        for proof in result.evidence:
            proof.verify(signal)
        return result


class CandidateFacet(ContractModel):
    key: Text
    category: Text
    definition: Text
    gap_type: Literal["attribute_gap", "value_gap", "coverage_gap", "retrieval_gap", "unresolved_intent"]
    requested_values: tuple[Scalar, ...] = ()
    demand_evidence: tuple[Evidence, ...] = ()
    fact_key: Text | None = None

    @model_validator(mode="after")
    def target(self):
        if self.gap_type in ("value_gap", "coverage_gap", "retrieval_gap") and not self.fact_key:
            raise ValueError("An existing-field gap requires fact_key")
        return self


class ExtractorSpec(ContractModel):
    name: Text
    version: Text
    model: StrictStr = ""
    prompt: StrictStr = ""
    parameters_json: StrictStr = "{}"

    @field_validator("parameters_json")
    @classmethod
    def parameters(cls, value):
        parsed = json.loads(value, object_pairs_hook=_pairs)
        if type(parsed) is not dict:
            raise ValueError("Extractor parameters must be a JSON object")
        return canonical_json(parsed)


class ExecutionFingerprint(ContractModel):
    source_hash: Digest
    context_hash: Digest
    fact_contract_hash: Digest
    extractor_spec_hash: Digest
    normalization_rules_hash: Digest

    @classmethod
    def build(cls, signal: Signal, fact: FactContract, spec: ExtractorSpec,
              normalization_rules=None) -> Self:
        # Revalidate at the trust boundary, even if a plugin used model_construct.
        signal = Signal.from_dict(signal.model_dump(mode="json"))
        fact = FactContract.from_dict(fact.model_dump(mode="json"))
        spec = ExtractorSpec.from_dict(spec.model_dump(mode="json"))
        if signal.category != fact.category:
            raise ValueError("Source and fact categories differ")
        if normalization_rules is not None and type(normalization_rules) is not dict:
            raise ValueError("Normalization rules must be a JSON object")
        return cls(source_hash=signal.document_hash, context_hash=signal.context_hash,
                   fact_contract_hash=fact.digest, extractor_spec_hash=content_hash(spec),
                   normalization_rules_hash=content_hash(normalization_rules or {}))

    @property
    def digest(self) -> str:
        return content_hash(self)
