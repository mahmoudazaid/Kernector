"""Citation KW_ONLY navigation fields (ADR 0020)."""

from __future__ import annotations

import pytest

from application.citations.location import PageLocation
from application.citations.navigation import CitationNavigation
from application.citations.parent import ParentSourceReference
from application.contracts import Citation
from application.errors import ApplicationValidationError
from domain.knowledge import SourceReference, SourceType


def _ref() -> SourceReference:
    return SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)


def test_new_fields_default_to_none() -> None:
    citation = Citation(_ref(), quote="excerpt", chunk_index=0)
    assert citation.title is None
    assert citation.canonical_uri is None
    assert citation.location is None
    assert citation.source_revision is None
    assert citation.parent_source is None
    assert citation.navigation is None


def test_positional_construction_still_works_for_legacy_fields() -> None:
    citation = Citation(_ref(), "quote text", 2, "ws_a", None)
    assert citation.quote == "quote text"
    assert citation.chunk_index == 2
    assert citation.workspace_id == "ws_a"
    assert citation.title is None


def test_kw_only_fields_reject_positional_extra_args() -> None:
    with pytest.raises(TypeError):
        Citation(  # type: ignore[misc]
            _ref(), None, None, None, None, "Title"
        )


def test_accepts_location_and_revision() -> None:
    citation = Citation(
        _ref(),
        title="Runbook",
        location=PageLocation(page=3),
        source_revision="abc123",
    )
    assert citation.title == "Runbook"
    assert citation.location == PageLocation(page=3)
    assert citation.source_revision == "abc123"


def test_rejects_invalid_location_type() -> None:
    with pytest.raises(ApplicationValidationError, match="location"):
        Citation(_ref(), location=object())  # type: ignore[arg-type]


def test_rejects_oversized_title() -> None:
    with pytest.raises(ApplicationValidationError, match="title"):
        Citation(_ref(), title="t" * 513)


def test_rejects_blank_canonical_uri() -> None:
    with pytest.raises(ApplicationValidationError, match="canonical_uri"):
        Citation(_ref(), canonical_uri="  ")


def test_rejects_invalid_parent_type() -> None:
    with pytest.raises(ApplicationValidationError, match="parent_source"):
        Citation(_ref(), parent_source=object())  # type: ignore[arg-type]


def test_accepts_parent_and_navigation() -> None:
    parent = ParentSourceReference(
        source_id="folder",
        source_type="knowledge_document",
        fallback_allowed=True,
    )
    nav = CitationNavigation(status="source_only", reason="legacy_ingest")
    citation = Citation(_ref(), parent_source=parent, navigation=nav)
    assert citation.parent_source is parent
    assert citation.navigation is nav


def test_frozen_slots_preserved() -> None:
    citation = Citation(_ref())
    with pytest.raises(AttributeError):
        citation.title = "x"  # type: ignore[misc]
