"""Multi-location degradation invariants (ADR 0020 D3 / D8)."""

from __future__ import annotations

from application.citations.location import PageLocation
from application.citations.navigation import CitationNavigation
from application.contracts import Citation
from domain.knowledge import SourceReference, SourceType


def _citation(**kwargs: object) -> Citation:
    return Citation(
        SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT),
        **kwargs,  # type: ignore[arg-type]
    )


def test_location_none_is_valid_for_legacy_and_incomplete_coverage() -> None:
    citation = _citation()
    assert citation.location is None


def test_precise_single_location_accepted_when_fully_covers() -> None:
    citation = _citation(location=PageLocation(page=2))
    assert citation.location == PageLocation(page=2)


def test_incomplete_coverage_uses_source_only_not_resolvable() -> None:
    """When no single location covers cited content, omit location + source_only."""
    nav = CitationNavigation(status="source_only", reason="not_resolvable")
    citation = _citation(navigation=nav)
    assert citation.location is None
    assert citation.navigation is not None
    assert citation.navigation.status == "source_only"
    assert citation.navigation.reason == "not_resolvable"


def test_legacy_ingest_navigation_without_fabricated_offsets() -> None:
    nav = CitationNavigation(status="source_only", reason="legacy_ingest")
    citation = _citation(navigation=nav)
    assert citation.location is None
    assert citation.navigation is not None
    assert citation.navigation.reason == "legacy_ingest"
