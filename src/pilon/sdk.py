"""Public v1 extension API. Package releases and contract versions are distinct."""
from .contracts import (
    CONTRACT_VERSION, CandidateFacet, ContractModel, Evidence, ExecutionFingerprint,
    ExtractionResult, ExtractorSpec, FactContract, Scalar, Signal, canonical_json,
    content_hash,
)
from .plugins import PluginInfo, list_plugins, load_plugin
from .protocols import Connector, Exporter, Extractor, Normalizer
from .integration import LegacyExtractorAdapter, signal_from_record

__all__ = ["CONTRACT_VERSION", "CandidateFacet", "ContractModel", "Evidence",
           "ExecutionFingerprint", "ExtractionResult", "ExtractorSpec", "FactContract",
           "Scalar", "Signal", "canonical_json", "content_hash", "PluginInfo",
           "list_plugins", "load_plugin", "Connector", "Exporter", "Extractor", "Normalizer",
           "LegacyExtractorAdapter", "signal_from_record"]
