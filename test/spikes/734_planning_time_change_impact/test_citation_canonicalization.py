"""Citation identifier canonicalization must not relax semantic support."""

from __future__ import annotations

import pytest

from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    EvidenceIndexEntry,
    canonicalize_identifier,
    validate_citations_for_impact,
)
from contracts.predictions import PredictedImpact


CATALOG = "shopnova-eval/SHN:SHN-187"


def _resolver(identifier: str) -> str | None:
    mapping = {
        "SHN-187": CATALOG,
        CATALOG: CATALOG,
    }
    return mapping.get(identifier)


RELATED = "shopnova-eval/SHN:SHN-188"


def _ctx(*, identity_resolver=_resolver) -> CitationContext:
    entry = EvidenceIndexEntry(
        artifact_id=CATALOG,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="shopnova ticket",
        supports_targets=frozenset({CATALOG}),
        supports_kinds=frozenset({"work_item"}),
    )
    related = EvidenceIndexEntry(
        artifact_id=RELATED,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="related",
        supports_targets=frozenset({CATALOG, RELATED}),
        supports_kinds=frozenset({"work_item"}),
    )
    return CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({CATALOG, RELATED}),
        index={CATALOG: entry, RELATED: related},
        identity_resolver=identity_resolver,
    )


def test_canonicalize_maps_unambiguous_external_id() -> None:
    assert canonicalize_identifier("SHN-187", _ctx()) == CATALOG


def test_canonicalize_maps_fragment_suffix_to_catalog_id() -> None:
    assert canonicalize_identifier("SHN-187#1", _ctx()) == CATALOG
    assert canonicalize_identifier(f"{CATALOG}#2", _ctx()) == CATALOG


def test_canonicalize_leaves_unknown_ids_unchanged() -> None:
    unknown = "transfer_routing_partner_records"
    assert canonicalize_identifier(unknown, _ctx()) == unknown
    assert canonicalize_identifier("SHN-999#1", _ctx()) == "SHN-999#1"


def test_external_id_citation_valid_when_catalog_supports_target() -> None:
    impact = PredictedImpact(
        kind="work_item",
        target_id="SHN-187",
        # Independent related evidence (canonicalizes; not sole self-cite).
        evidence_refs=(RELATED,),
        confidence=None,
    )
    validate_citations_for_impact(impact, context=_ctx())


def test_unknown_invented_slug_still_fails_closed() -> None:
    impact = PredictedImpact(
        kind="work_item",
        target_id="transfer_routing_partner_records",
        evidence_refs=("transfer_routing_partner_records",),
        confidence=None,
    )
    with pytest.raises(CitationValidationError, match="does not resolve"):
        validate_citations_for_impact(impact, context=_ctx())


def test_mapped_id_still_requires_semantic_support() -> None:
    impact = PredictedImpact(
        kind="requirement",
        target_id="SHN-187",
        evidence_refs=("SHN-187",),
        confidence=None,
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(impact, context=_ctx())
