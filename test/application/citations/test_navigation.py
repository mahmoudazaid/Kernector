"""Unit tests for CitationNavigation structural rules (ADR 0020 D6)."""

from __future__ import annotations

import pytest

from application.citations.navigation import CitationNavigation
from application.contracts import Citation
from application.errors import ApplicationValidationError
from domain.knowledge import SourceReference, SourceType


def _citation(**kwargs: object) -> Citation:
    return Citation(
        SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT),
        **kwargs,  # type: ignore[arg-type]
    )


def test_available_requires_no_reason_and_uri_on_citation() -> None:
    nav = CitationNavigation(status="available")
    citation = _citation(
        canonical_uri="https://example.test/doc", navigation=nav
    )
    assert citation.navigation is nav
    assert citation.canonical_uri == "https://example.test/doc"


def test_available_rejects_reason() -> None:
    with pytest.raises(ApplicationValidationError, match="reason"):
        CitationNavigation(status="available", reason="missing_uri")


def test_available_without_uri_rejected_on_citation() -> None:
    nav = CitationNavigation(status="available")
    with pytest.raises(ApplicationValidationError, match="canonical_uri"):
        _citation(navigation=nav)


def test_available_rejects_blank_uri_on_citation() -> None:
    nav = CitationNavigation(status="available")
    with pytest.raises(ApplicationValidationError, match="canonical_uri"):
        _citation(canonical_uri="   ", navigation=nav)


@pytest.mark.parametrize(
    "status", ["source_only", "unavailable", "unsupported"]
)
def test_non_available_requires_reason(status: str) -> None:
    with pytest.raises(ApplicationValidationError, match="reason"):
        CitationNavigation(status=status)


def test_source_only_with_reason_allows_missing_uri() -> None:
    nav = CitationNavigation(status="source_only", reason="legacy_ingest")
    citation = _citation(navigation=nav)
    assert citation.canonical_uri is None
    assert citation.navigation is nav


def test_unavailable_with_unauthorized() -> None:
    nav = CitationNavigation(status="unavailable", reason="unauthorized")
    assert _citation(navigation=nav).navigation is nav


def test_unsupported_requires_unsupported_format() -> None:
    with pytest.raises(ApplicationValidationError, match="unsupported_format"):
        CitationNavigation(status="unsupported", reason="deleted")


def test_unsupported_accepts_unsupported_format() -> None:
    nav = CitationNavigation(
        status="unsupported", reason="unsupported_format"
    )
    assert nav.reason == "unsupported_format"


def test_unknown_status_rejected() -> None:
    with pytest.raises(ApplicationValidationError, match="status"):
        CitationNavigation(status="openable")  # type: ignore[arg-type]


def test_unknown_reason_rejected() -> None:
    with pytest.raises(ApplicationValidationError, match="reason"):
        CitationNavigation(status="source_only", reason="mystery")


def test_uri_alone_does_not_coerce_available() -> None:
    nav = CitationNavigation(status="source_only", reason="not_resolvable")
    citation = _citation(
        canonical_uri="https://example.test/doc", navigation=nav
    )
    assert citation.navigation is not None
    assert citation.navigation.status == "source_only"
