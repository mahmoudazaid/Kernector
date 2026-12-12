"""Unit tests for ParentSourceReference (ADR 0020 D10)."""

from __future__ import annotations

import pytest

from application.citations.parent import ParentSourceReference
from application.errors import ApplicationValidationError


def test_parent_requires_identity_fields() -> None:
    parent = ParentSourceReference(
        source_id="folder-1", source_type="knowledge_document"
    )
    assert parent.source_id == "folder-1"
    assert parent.source_type == "knowledge_document"
    assert parent.authorization_result == "not_checked"
    assert parent.fallback_allowed is False
    assert parent.fallback_used is False


@pytest.mark.parametrize("blank", ["", "  "])
def test_parent_rejects_blank_source_id(blank: str) -> None:
    with pytest.raises(ApplicationValidationError, match="source_id"):
        ParentSourceReference(source_id=blank, source_type="doc")


@pytest.mark.parametrize("blank", ["", "  "])
def test_parent_rejects_blank_source_type(blank: str) -> None:
    with pytest.raises(ApplicationValidationError, match="source_type"):
        ParentSourceReference(source_id="id", source_type=blank)


@pytest.mark.parametrize("result", ["allowed", "denied", "not_checked"])
def test_parent_accepts_closed_authorization_results(result: str) -> None:
    parent = ParentSourceReference(
        source_id="id",
        source_type="doc",
        authorization_result=result,
    )
    assert parent.authorization_result == result


def test_parent_rejects_unknown_authorization_result() -> None:
    with pytest.raises(ApplicationValidationError, match="authorization_result"):
        ParentSourceReference(
            source_id="id",
            source_type="doc",
            authorization_result="maybe",
        )


def test_not_checked_does_not_imply_allowed() -> None:
    parent = ParentSourceReference(
        source_id="id",
        source_type="doc",
        authorization_result="not_checked",
        fallback_allowed=False,
    )
    assert parent.authorization_result != "allowed"
    assert parent.fallback_allowed is False


def test_fallback_used_requires_fallback_allowed() -> None:
    with pytest.raises(ApplicationValidationError, match="fallback_allowed"):
        ParentSourceReference(
            source_id="id",
            source_type="doc",
            fallback_allowed=False,
            fallback_used=True,
        )


def test_fallback_used_with_allowed() -> None:
    parent = ParentSourceReference(
        source_id="id",
        source_type="doc",
        fallback_allowed=True,
        fallback_used=True,
    )
    assert parent.fallback_used is True


def test_parent_optional_title_and_uri_bounds() -> None:
    parent = ParentSourceReference(
        source_id="id",
        source_type="doc",
        title="Parent",
        canonical_uri="https://example.test/parent",
        workspace_id="ws_1",
    )
    assert parent.title == "Parent"
    assert parent.workspace_id == "ws_1"


def test_parent_rejects_oversized_title() -> None:
    with pytest.raises(ApplicationValidationError, match="title"):
        ParentSourceReference(
            source_id="id", source_type="doc", title="t" * 513
        )
