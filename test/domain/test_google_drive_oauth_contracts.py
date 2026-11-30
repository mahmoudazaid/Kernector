from __future__ import annotations

import pytest

from domain.errors import DomainValidationError
from domain.google_drive.oauth import (
    DriveOAuthConnection,
    DriveOAuthStateBinding,
    DriveSelectionItem,
    DriveSyncSnapshot,
    WorkspaceDriveSelection,
    new_drive_connection_id,
)


def test_new_drive_connection_id_is_opaque_and_stable_shape() -> None:
    first = new_drive_connection_id()
    second = new_drive_connection_id()

    assert first.startswith("gdc_")
    assert second.startswith("gdc_")
    assert first != second


def test_connection_repr_redacts_tokens() -> None:
    connection = DriveOAuthConnection(
        connection_id="gdc_123",
        refresh_token="1//refresh-secret",
        access_token="ya29.access-secret",
        account_email="ada@example.com",
        granted_scopes=frozenset({"scope:a", "scope:b"}),
    )

    text = repr(connection)

    assert "1//refresh-secret" not in text
    assert "ya29.access-secret" not in text
    assert "***" in text
    assert "ada@example.com" in text


def test_workspace_selection_keeps_folder_and_file_selections_separate() -> None:
    selection = WorkspaceDriveSelection(
        connection_id="gdc_123",
        folders=(DriveSelectionItem(id="folder-1", name="Specs"),),
        files=(DriveSelectionItem(id="file-1", name="cases.md"),),
        last_sync=DriveSyncSnapshot(
            synced_at="2026-11-29T13:00:00+00:00",
            new_count=1,
            updated_count=2,
            unchanged_count=3,
            failed_count=0,
        ),
    )

    assert selection.folders[0].id == "folder-1"
    assert selection.files[0].id == "file-1"
    assert selection.last_sync is not None
    assert selection.last_sync.updated_count == 2


@pytest.mark.parametrize(
    ("field", "kwargs"),
    [
        ("connection_id", {"connection_id": "   "}),
        ("refresh_token", {"refresh_token": "   "}),
        ("account_email_unverified", {"account_email_unverified": "yes"}),
        ("reauthorization_required", {"reauthorization_required": "yes"}),
    ],
)
def test_connection_rejects_invalid_values(field: str, kwargs: dict[str, object]) -> None:
    base = {
        "connection_id": "gdc_123",
        "refresh_token": "1//refresh-secret",
        "access_token": "ya29.secret",
        "account_email": "ada@example.com",
    }
    base.update(kwargs)

    with pytest.raises(DomainValidationError, match=field):
        DriveOAuthConnection(**base)


def test_state_binding_requires_management_context_and_connection_id() -> None:
    with pytest.raises(DomainValidationError, match="management_context"):
        DriveOAuthStateBinding(
            token="csrf-token",
            user_id="usr_1",
            connection_id="gdc_123",
            management_context="   ",
            expires_at=1.0,
        )

    with pytest.raises(DomainValidationError, match="connection_id"):
        DriveOAuthStateBinding(
            token="csrf-token",
            user_id="usr_1",
            connection_id="   ",
            management_context="company_connection_manage",
            expires_at=1.0,
        )
