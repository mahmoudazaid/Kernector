"""Composition lifecycle coverage for the company-managed Drive OAuth redesign."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from composition.google_drive.connection import (
    DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
    after_google_drive_document_deleted,
    disconnect_google_drive_oauth,
    drive_connection_store,
    drive_selection_store,
    google_drive_status,
)
from composition.google_drive.models import GoogleDriveSelectedItem
from composition.google_drive.selection import put_google_drive_selection
from domain.google_drive.oauth import (
    DriveOAuthConnection,
    DriveSelectionItem,
    WorkspaceDriveSelection,
)
from infrastructure.config import GoogleOAuthSettings, load_settings
from infrastructure.connectors.google_drive.oauth import (
    DRIVE_FILE_SCOPE,
    DRIVE_READ_SCOPE,
    GoogleOAuthConnection,
    GoogleOAuthConnectionStore,
)
from infrastructure.connectors.google_drive.oauth import (
    GoogleDriveSelectedItem as StoredItem,
)
from infrastructure.connectors.google_drive.sql_oauth import SqlDriveOAuthConnectionStore


class FakeGateway:
    def __init__(self) -> None:
        self.revoked: list[str] = []

    def revoke(self, token: str) -> None:
        self.revoked.append(token)


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    loaded = load_settings()
    return replace(
        loaded,
        google_oauth=GoogleOAuthSettings(
            client_id="client.apps.googleusercontent.com",
            client_secret="client-secret",
            redirect_uri=("http://127.0.0.1:8000/api/v1/connectors/google-drive/oauth/callback"),
            frontend_redirect="http://localhost:3000/documents",
            token_path=tmp_path / "conn.json",
            state_path=tmp_path / "state.json",
            state_ttl_seconds=600,
        ),
    )


def _seed_connection(settings, *, refresh_token: str = "1//refresh-secret") -> None:
    drive_connection_store(settings).underlying_connection_store().save(
        DriveOAuthConnection(
            connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
            refresh_token=refresh_token,
            access_token="ya29.access-secret",
            account_email="ada@example.com",
            granted_scopes=frozenset({DRIVE_READ_SCOPE, DRIVE_FILE_SCOPE}),
        )
    )


class _ProbeConnector:
    def get_item(self, item_id: str):
        kind = "folder" if item_id.startswith("folder") else "file"
        return type(
            "Remote",
            (),
            {
                "id": item_id,
                "name": item_id.title(),
                "kind": kind,
                "supported": True,
            },
        )()


def test_legacy_json_import_is_idempotent_and_splits_selection(settings) -> None:
    GoogleOAuthConnectionStore(settings.google_oauth.token_path).save(
        GoogleOAuthConnection(
            refresh_token="1//legacy-refresh",
            access_token="ya29.legacy",
            account_email="legacy@example.com",
            last_synced_at="2026-01-01T00:00:00+00:00",
            last_sync_new=1,
            last_sync_updated=2,
            last_sync_unchanged=3,
            last_sync_failed=0,
            reauthorization_required=False,
            folders=(StoredItem(id="folder-1", name="Specs"),),
            files=(StoredItem(id="file-1", name="Notes"),),
            granted_scopes=frozenset({DRIVE_READ_SCOPE}),
        )
    )

    first = google_drive_status(settings)
    second = google_drive_status(settings)

    assert first.connected is True
    assert first.account_email == "legacy@example.com"
    assert first.folder_count == 1
    assert first.last_sync is not None
    assert first.last_sync.updated_count == 2
    assert second.connected is True
    assert settings.google_oauth.token_path.exists() is False

    credential = SqlDriveOAuthConnectionStore(
        settings.google_oauth.token_path.with_suffix(".sqlite")
    ).load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
    assert credential is not None
    assert not hasattr(credential, "folders")
    selection = drive_selection_store(settings).load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
    assert selection is not None
    assert selection.folders == (DriveSelectionItem(id="folder-1", name="Specs"),)
    assert selection.files == (DriveSelectionItem(id="file-1", name="Notes"),)


def test_document_delete_updates_selection_not_credential(settings) -> None:
    _seed_connection(settings)
    drive_selection_store(settings).save(
        WorkspaceDriveSelection(
            connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
            files=(
                DriveSelectionItem(id="file-keep", name="Keep"),
                DriveSelectionItem(id="file-drop", name="Drop"),
            ),
        )
    )

    after_google_drive_document_deleted(settings, "file-drop")

    selection = drive_selection_store(settings).load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
    assert selection is not None
    assert [item.id for item in selection.files] == ["file-keep"]
    credential = (
        drive_connection_store(settings)
        .underlying_connection_store()
        .load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
    )
    assert credential is not None
    assert credential.refresh_token == "1//refresh-secret"


def test_clearing_workspace_selection_does_not_revoke_shared_grant(settings) -> None:
    _seed_connection(settings)
    gateway = FakeGateway()
    put_google_drive_selection(
        settings,
        folders=(GoogleDriveSelectedItem(id="folder-1", name="Specs"),),
        files=(),
        connection_store=drive_connection_store(settings),
        connector_factory=lambda: _ProbeConnector(),
    )

    put_google_drive_selection(
        settings,
        folders=(),
        files=(),
        connection_store=drive_connection_store(settings),
        connector_factory=lambda: _ProbeConnector(),
    )

    assert gateway.revoked == []
    assert (
        drive_connection_store(settings)
        .underlying_connection_store()
        .load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
        is not None
    )
    assert drive_selection_store(settings).load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID) is not None
    status = google_drive_status(settings)
    assert status.connected is True
    assert status.setup_required is True


def test_disconnect_revokes_shared_grant_and_clears_selection(settings) -> None:
    _seed_connection(settings)
    drive_selection_store(settings).save(
        WorkspaceDriveSelection(
            connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
            folders=(DriveSelectionItem(id="folder-1", name="Specs"),),
        )
    )
    gateway = FakeGateway()

    disconnect_google_drive_oauth(
        settings,
        connection_store=drive_connection_store(settings),
        gateway=gateway,
    )

    assert gateway.revoked == ["1//refresh-secret"]
    assert (
        drive_connection_store(settings)
        .underlying_connection_store()
        .load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
        is None
    )
    assert drive_selection_store(settings).load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID) is None


def test_disconnect_does_not_reimport_legacy_json_grant(settings) -> None:
    GoogleOAuthConnectionStore(settings.google_oauth.token_path).save(
        GoogleOAuthConnection(
            refresh_token="1//legacy-refresh",
            access_token="ya29.legacy",
            account_email="legacy@example.com",
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_failed=None,
            reauthorization_required=False,
            granted_scopes=frozenset({DRIVE_READ_SCOPE}),
        )
    )
    assert google_drive_status(settings).connected is True
    assert settings.google_oauth.token_path.exists() is False
    gateway = FakeGateway()

    disconnect_google_drive_oauth(
        settings,
        connection_store=drive_connection_store(settings),
        gateway=gateway,
    )

    status = google_drive_status(settings)
    assert gateway.revoked == ["1//legacy-refresh"]
    assert status.connected is False
    assert (
        drive_connection_store(settings)
        .underlying_connection_store()
        .load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
        is None
    )
    assert settings.google_oauth.token_path.exists() is False
