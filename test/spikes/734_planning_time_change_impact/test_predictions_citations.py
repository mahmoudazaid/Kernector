"""Predictions + citation relevance validation."""

from __future__ import annotations

import pytest

from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    EvidenceIndexEntry,
    validate_citations_for_impact,
)
from contracts.predictions import PredictedImpact, PredictionContractError, validate_prediction


def _pins():
    return {"config": "A", "prompt_content_hashes": {"impact_identification": "x" * 64}}


def test_malformed_empty_impacts_rejected() -> None:
    with pytest.raises(PredictionContractError, match="empty impacts"):
        validate_prediction(
            {
                "case_id": "c1",
                "config": "A",
                "adapter_version": "0.1.0",
                "pins": _pins(),
                "impacts": [],
                "abstained_dimensions": [],
                "unsupported_dimensions": [],
                "no_impact": False,
                "product_gaps": [],
            }
        )


def test_no_impact_prediction_ok() -> None:
    pred = validate_prediction(
        {
            "case_id": "c1",
            "config": "A",
            "adapter_version": "0.1.0",
            "pins": _pins(),
            "impacts": [],
            "abstained_dimensions": [],
            "unsupported_dimensions": [],
            "no_impact": True,
            "product_gaps": [],
        }
    )
    assert pred.no_impact is True


def test_citation_resolve_alone_insufficient_for_relevance() -> None:
    impact = PredictedImpact(
        kind="work_item",
        target_id="WI-1",
        evidence_refs=("art-unrelated",),
        confidence=None,
    )
    entry = EvidenceIndexEntry(
        artifact_id="art-unrelated",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="unrelated note",
        supports_targets=frozenset({"WI-OTHER"}),
        supports_kinds=frozenset({"work_item"}),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"art-unrelated"}),
        index={"art-unrelated": entry},
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(impact, context=ctx)


def test_citation_supporting_claim_passes() -> None:
    impact = PredictedImpact(
        kind="requirement",
        target_id="REQ-1",
        evidence_refs=("art-1",),
        confidence=0.9,
    )
    entry = EvidenceIndexEntry(
        artifact_id="art-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="REQ-1 affected",
        supports_targets=frozenset({"REQ-1"}),
        supports_kinds=frozenset({"requirement"}),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"art-1"}),
        index={"art-1": entry},
    )
    validate_citations_for_impact(impact, context=ctx)


def test_future_citation_rejected() -> None:
    impact = PredictedImpact(
        kind="test",
        target_id="T-1",
        evidence_refs=("art-future",),
        confidence=None,
    )
    entry = EvidenceIndexEntry(
        artifact_id="art-future",
        workspace_id="ws",
        project_id="proj",
        revision_at="2025-01-01T00:00:00Z",
        content="future",
        supports_targets=frozenset({"T-1"}),
        supports_kinds=frozenset({"test"}),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"art-future"}),
        index={"art-future": entry},
    )
    with pytest.raises(CitationValidationError, match="cutoff"):
        validate_citations_for_impact(impact, context=ctx)
