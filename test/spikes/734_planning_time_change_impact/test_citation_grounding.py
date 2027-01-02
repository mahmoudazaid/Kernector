"""Citation grounding regressions: supported, unsupported, missing, conflicting."""

from __future__ import annotations

import pytest

from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    EvidenceIndexEntry,
    diagnose_prediction_citations,
    summarize_citation_validity,
    validate_citations_for_impact,
)
from contracts.predictions import PredictedImpact


def _ctx(
    *,
    index: dict[str, EvidenceIndexEntry],
    authorized: frozenset[str] | None = None,
) -> CitationContext:
    return CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=authorized
        if authorized is not None
        else frozenset(index),
        index=index,
    )


def test_supported_citation_with_independent_evidence() -> None:
    entry = EvidenceIndexEntry(
        artifact_id="ART-REL",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-06-01T00:00:00Z",
        content="relates WI-1 to REQ-9",
        supports_targets=frozenset({"WI-1", "REQ-9"}),
        supports_kinds=frozenset({"requirement"}),
    )
    impact = PredictedImpact(
        kind="requirement",
        target_id="REQ-9",
        evidence_refs=("ART-REL",),
        confidence=None,
    )
    validate_citations_for_impact(impact, context=_ctx(index={"ART-REL": entry}))


def test_missing_evidence_refs_fail_closed() -> None:
    impact = PredictedImpact(
        kind="work_item",
        target_id="WI-1",
        evidence_refs=(),
        confidence=None,
    )
    with pytest.raises(CitationValidationError, match="requires evidence_refs"):
        validate_citations_for_impact(impact, context=_ctx(index={}))


def test_unsupported_kind_fail_closed() -> None:
    entry = EvidenceIndexEntry(
        artifact_id="ART-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="story",
        supports_targets=frozenset({"WI-1"}),
        supports_kinds=frozenset({"work_item"}),
    )
    impact = PredictedImpact(
        kind="test",
        target_id="WI-1",
        evidence_refs=("ART-1",),
        confidence=None,
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(
            impact, context=_ctx(index={"ART-1": entry})
        )


def test_sole_self_citation_rejected() -> None:
    entry = EvidenceIndexEntry(
        artifact_id="WI-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="self",
        supports_targets=frozenset({"WI-1"}),
        supports_kinds=frozenset({"work_item"}),
    )
    impact = PredictedImpact(
        kind="work_item",
        target_id="WI-1",
        evidence_refs=("WI-1",),
        confidence=None,
    )
    with pytest.raises(CitationValidationError, match="sole self-citation"):
        validate_citations_for_impact(
            impact, context=_ctx(index={"WI-1": entry})
        )


def test_conflicting_evidence_diagnoses_per_claim() -> None:
    good = EvidenceIndexEntry(
        artifact_id="ART-G",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="ok",
        supports_targets=frozenset({"T-1", "ART-G"}),
        supports_kinds=frozenset({"conflict"}),
    )
    bad = EvidenceIndexEntry(
        artifact_id="ART-B",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="wrong kind",
        supports_targets=frozenset({"T-2"}),
        supports_kinds=frozenset({"work_item"}),
    )
    impacts = (
        PredictedImpact(
            kind="conflict",
            target_id="T-1",
            evidence_refs=("ART-G",),
            confidence=None,
        ),
        PredictedImpact(
            kind="test",
            target_id="T-2",
            evidence_refs=("ART-B",),
            confidence=None,
        ),
        PredictedImpact(
            kind="work_item",
            target_id="MISSING",
            evidence_refs=("NOPE",),
            confidence=None,
        ),
    )
    diagnoses = diagnose_prediction_citations(
        impacts, context=_ctx(index={"ART-G": good, "ART-B": bad})
    )
    assert [d.valid for d in diagnoses] == [True, False, False]
    summary = summarize_citation_validity(diagnoses)
    assert summary.claim_valid_count == 1
    assert summary.claim_total == 3
    assert summary.case_valid is False
