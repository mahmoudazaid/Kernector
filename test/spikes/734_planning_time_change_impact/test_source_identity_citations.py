"""Regression: catalog vs external ID citation index + claim metrics (#734)."""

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
from contracts.source_identity import (
    IdentityResolutionError,
    JiraCatalogIdentityMap,
    impact_kinds_for_source_type,
)


PREFIX = "shopnova-eval/SHN:"


def _map(*external_ids: str) -> JiraCatalogIdentityMap:
    return JiraCatalogIdentityMap.build(
        instance_id="shopnova-eval",
        project_key="SHN",
        external_ids=external_ids,
    )


def test_catalog_and_external_id_equivalence() -> None:
    identity = _map("SHN-361", "SHN-187")
    assert identity.to_catalog("SHN-361") == f"{PREFIX}SHN-361"
    assert identity.to_catalog(f"{PREFIX}SHN-361") == f"{PREFIX}SHN-361"
    assert identity.to_external(f"{PREFIX}SHN-187") == "SHN-187"


def test_unknown_identifier_rejected() -> None:
    identity = _map("SHN-187")
    with pytest.raises(IdentityResolutionError, match="unknown"):
        identity.to_catalog("SHN-999")


def test_cross_workspace_identifier_rejected() -> None:
    identity = _map("SHN-187")
    with pytest.raises(IdentityResolutionError, match="cross-workspace"):
        identity.to_catalog("other-eval/SHN:SHN-187")


def test_ambiguous_external_mapping_rejected() -> None:
    with pytest.raises(IdentityResolutionError, match="ambiguous"):
        JiraCatalogIdentityMap.build_multi(
            [
                ("shopnova-eval", "SHN", "SHN-1"),
                ("other-eval", "SHN", "SHN-1"),
            ]
        )


def test_valid_direct_evidence_with_catalog_targets() -> None:
    identity = _map("SHN-337", "SHN-338")
    catalog = identity.to_catalog("SHN-337")
    related = identity.to_catalog("SHN-338")
    impact = PredictedImpact(
        kind="requirement",
        target_id=catalog,
        evidence_refs=(related,),
        confidence=None,
    )
    entry = EvidenceIndexEntry(
        artifact_id=related,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="related evidence",
        supports_targets=frozenset({catalog, related}),
        supports_kinds=impact_kinds_for_source_type("technical_story"),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({related}),
        index={related: entry},
    )
    validate_citations_for_impact(impact, context=ctx)


def test_valid_relationship_evidence_catalogized() -> None:
    identity = _map("SHN-187", "SHN-361")
    cited = identity.to_catalog("SHN-187")
    target = identity.to_catalog("SHN-361")
    impact = PredictedImpact(
        kind="conflict",
        target_id=target,
        evidence_refs=(cited,),
        confidence=None,
    )
    # Citing SHN-187 (related story) for a conflict claim about SHN-361.
    entry = EvidenceIndexEntry(
        artifact_id=cited,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="related story",
        supports_targets=frozenset(
            {
                identity.to_catalog("SHN-361"),
                identity.to_catalog("SHN-187"),
            }
        ),
        supports_kinds=impact_kinds_for_source_type("bug"),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({cited}),
        index={cited: entry},
    )
    validate_citations_for_impact(impact, context=ctx)


def test_unsupported_target_shn508_does_not_support_shn188() -> None:
    identity = _map("SHN-508", "SHN-187", "SHN-188")
    cited = identity.to_catalog("SHN-508")
    target = identity.to_catalog("SHN-188")
    impact = PredictedImpact(
        kind="requirement",
        target_id=target,
        evidence_refs=(cited,),
        confidence=None,
    )
    # Corpus: SHN-508 Tests→SHN-187 only — no edge to SHN-188.
    entry = EvidenceIndexEntry(
        artifact_id=cited,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="test",
        supports_targets=frozenset(
            {identity.to_catalog("SHN-508"), identity.to_catalog("SHN-187")}
        ),
        supports_kinds=impact_kinds_for_source_type("test"),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({cited}),
        index={cited: entry},
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(impact, context=ctx)


def test_test_plan_and_test_execution_support_test_kinds() -> None:
    assert impact_kinds_for_source_type("test_plan") == frozenset(
        {"test", "regression_risk"}
    )
    assert impact_kinds_for_source_type("test_execution") == frozenset(
        {"test", "regression_risk"}
    )


def test_unsupported_impact_kind_for_source_type() -> None:
    identity = _map("SHN-508")
    catalog = identity.to_catalog("SHN-508")
    impact = PredictedImpact(
        kind="requirement",
        target_id=catalog,
        evidence_refs=(catalog,),
        confidence=None,
    )
    entry = EvidenceIndexEntry(
        artifact_id=catalog,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="test ticket",
        supports_targets=frozenset({catalog}),
        supports_kinds=impact_kinds_for_source_type("test"),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({catalog}),
        index={catalog: entry},
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(impact, context=ctx)


def test_missing_citations_still_fail() -> None:
    impact = PredictedImpact(
        kind="work_item",
        target_id="WI-1",
        evidence_refs=(),
        confidence=None,
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset(),
        index={},
    )
    with pytest.raises(CitationValidationError, match="requires evidence_refs"):
        validate_citations_for_impact(impact, context=ctx)


def test_claim_level_diagnostics_validate_every_claim() -> None:
    identity = _map("SHN-187", "SHN-361", "SHN-188")
    c187 = identity.to_catalog("SHN-187")
    c361 = identity.to_catalog("SHN-361")
    c188 = identity.to_catalog("SHN-188")
    entry_361 = EvidenceIndexEntry(
        artifact_id=c361,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="bug",
        supports_targets=frozenset({c361, c187}),
        supports_kinds=impact_kinds_for_source_type("bug"),
    )
    entry_187 = EvidenceIndexEntry(
        artifact_id=c187,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="story",
        supports_targets=frozenset({c187, c361}),
        supports_kinds=impact_kinds_for_source_type("user_story"),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({c187, c361}),
        index={c187: entry_187, c361: entry_361},
    )
    impacts = (
        PredictedImpact(
            kind="conflict",
            target_id=c361,
            # Independent evidence (not sole self-cite).
            evidence_refs=(c187,),
            confidence=None,
        ),
        PredictedImpact(
            kind="requirement",
            target_id=c188,
            evidence_refs=(c187,),
            confidence=None,
        ),
    )
    diagnoses = diagnose_prediction_citations(impacts, context=ctx)
    assert len(diagnoses) == 2
    assert diagnoses[0].valid is True
    assert diagnoses[1].valid is False
    summary = summarize_citation_validity(diagnoses)
    assert summary.case_status == "invalid"
    assert summary.claim_valid_count == 1
    assert summary.claim_total == 2
    assert summary.case_valid is False


def test_zero_impact_citation_validity_not_applicable() -> None:
    summary = summarize_citation_validity(())
    assert summary.case_status == "not_applicable"
    assert summary.case_valid is None
    assert summary.claim_valid_count == 0
    assert summary.claim_total == 0


def test_external_id_in_supports_targets_fails_against_catalog_claim() -> None:
    """Reproduces the Config A harness defect: external vs catalog mismatch."""
    impact = PredictedImpact(
        kind="conflict",
        target_id=f"{PREFIX}SHN-361",
        evidence_refs=(f"{PREFIX}SHN-187",),
        confidence=None,
    )
    entry = EvidenceIndexEntry(
        artifact_id=f"{PREFIX}SHN-187",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="bug",
        # Defect: external IDs only — catalog target_id will not match.
        supports_targets=frozenset({"SHN-361"}),
        supports_kinds=frozenset({"conflict"}),
    )
    ctx = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({f"{PREFIX}SHN-187"}),
        index={f"{PREFIX}SHN-187": entry},
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(impact, context=ctx)
