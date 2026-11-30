"""An intentional wire-shape change must update the versioned schema fixture."""
import json
from pathlib import Path

from pilon.sdk import (CandidateFacet, Evidence, ExecutionFingerprint,
                       ExtractionResult, ExtractorSpec, FactContract, Signal)


def test_v1_public_json_schemas_match_approved_fixture():
    expected = json.loads((Path(__file__).parent / 'fixtures' /
                           'sdk-contracts-v1.json').read_text('utf-8'))
    actual = {model.__name__: model.model_json_schema(mode='validation') for model in (
        CandidateFacet, Evidence, ExecutionFingerprint, ExtractionResult,
        ExtractorSpec, FactContract, Signal)}
    assert actual == expected
