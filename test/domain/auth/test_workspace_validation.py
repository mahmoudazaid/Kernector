"""New workspace id + display name validation (#583)."""

from __future__ import annotations

import pytest

from domain.auth.workspace_validation import (
    WorkspaceValidationError,
    validate_new_workspace,
)


def test_validate_new_workspace_normalizes_trimmed_valid_inputs() -> None:
    result = validate_new_workspace("  Acme_1  ", "  Acme Labs  ")
    assert result.workspace_id == "Acme_1"
    assert result.name == "Acme Labs"


def test_validate_new_workspace_rejects_empty_or_whitespace_id() -> None:
    with pytest.raises(WorkspaceValidationError, match="workspace_id"):
        validate_new_workspace("   ", "Acme")


def test_validate_new_workspace_rejects_id_outside_charset_or_length() -> None:
    with pytest.raises(WorkspaceValidationError, match="workspace_id"):
        validate_new_workspace("bad id!", "Acme")
    with pytest.raises(WorkspaceValidationError, match="workspace_id"):
        validate_new_workspace("x" * 65, "Acme")


def test_validate_new_workspace_rejects_empty_name_after_trim() -> None:
    with pytest.raises(WorkspaceValidationError, match="name"):
        validate_new_workspace("acme", "   ")


def test_validate_new_workspace_rejects_name_over_128_or_with_controls() -> None:
    with pytest.raises(WorkspaceValidationError, match="name"):
        validate_new_workspace("acme", "n" * 129)
    with pytest.raises(WorkspaceValidationError, match="name"):
        validate_new_workspace("acme", "Acme\nLabs")
    with pytest.raises(WorkspaceValidationError, match="name"):
        validate_new_workspace("acme", "Acme\x00Labs")
