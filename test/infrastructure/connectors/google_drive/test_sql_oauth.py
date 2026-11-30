from __future__ import annotations

import os
from pathlib import Path

import pytest

from domain.google_drive.oauth import (
    DriveOAuthConnection,
    DriveSelectionItem,
    DriveSyncSnapshot,
    WorkspaceDriveSelection,
)
from infrastructure.connectors.google_drive.sql_oauth import (
    SqlDriveOAuthConnectionStore,
    SqlDriveOAuthStateStore,
    SqlWorkspaceDriveSelectionStore,
)


def _connection(connection_id: str = "gdc_1", **overrides: object) -> DriveOAuthConnection:
    values = {
        "connection_id": connection_id,
        "refresh_token": "1//refresh-secret",
        "access_token": "ya29.access-secret",
        "account_email": "ada@example.com",
        "account_email_unverified": False,
        "granted_scopes": frozenset({"scope:a", "scope:b"}),
        "reauthorization_required": False,
    }
    values.update(overrides)
    return DriveOAuthConnection(**values)


def test_connection_store_isolates_rows_by_connection_id(tmp_path: Path) -> None:
    store = SqlDriveOAuthConnectionStore(tmp_path / "drive.sqlite")
    store.save(_connection("gdc_a", account_email="a@example.com"))
    store.save(_connection("gdc_b", account_email="b@example.com"))

    assert store.load("gdc_a").account_email == "a@example.com"
    assert store.load("gdc_b").account_email == "b@example.com"
    assert {row.connection_id for row in store.list()} == {"gdc_a", "gdc_b"}


def test_connection_mutate_rolls_back_on_error(tmp_path: Path) -> None:
    store = SqlDriveOAuthConnectionStore(tmp_path / "drive.sqlite")
    store.save(_connection())

    with pytest.raises(RuntimeError, match="boom"):
        store.mutate("gdc_1", lambda current: (_ for _ in ()).throw(RuntimeError("boom")))

    loaded = store.load("gdc_1")
    assert loaded is not None
    assert loaded.account_email == "ada@example.com"


def test_connection_sqlite_file_is_owner_readable_only(tmp_path: Path) -> None:
    path = tmp_path / "drive.sqlite"
    previous = os.umask(0)
    try:
        SqlDriveOAuthConnectionStore(path).save(_connection())
    finally:
        os.umask(previous)

    assert path.stat().st_mode & 0o777 == 0o600


def test_state_is_single_use_and_rejects_mismatched_binding_without_erasing(
    tmp_path: Path,
) -> None:
    store = SqlDriveOAuthStateStore(tmp_path / "drive.sqlite", ttl_seconds=600)
    token = store.issue(
        user_id="usr_a",
        connection_id="gdc_1",
        management_context="company_connection_manage",
    )

    assert (
        store.consume(
            token,
            user_id="usr_a",
            connection_id="gdc_other",
            management_context="company_connection_manage",
        )
        is False
    )
    assert (
        store.consume(
            token,
            user_id="usr_a",
            connection_id="gdc_1",
            management_context="company_connection_manage",
        )
        is True
    )
    assert (
        store.consume(
            token,
            user_id="usr_a",
            connection_id="gdc_1",
            management_context="company_connection_manage",
        )
        is False
    )


def test_unknown_consume_does_not_erase_pending_state(tmp_path: Path) -> None:
    store = SqlDriveOAuthStateStore(tmp_path / "drive.sqlite", ttl_seconds=600)
    token = store.issue(
        user_id="usr_a",
        connection_id="gdc_1",
        management_context="company_connection_manage",
    )

    assert (
        store.consume(
            "unknown",
            user_id="usr_a",
            connection_id="gdc_1",
            management_context="company_connection_manage",
        )
        is False
    )
    assert (
        store.consume(
            token,
            user_id="usr_a",
            connection_id="gdc_1",
            management_context="company_connection_manage",
        )
        is True
    )


def test_expired_state_is_rejected(tmp_path: Path) -> None:
    store = SqlDriveOAuthStateStore(tmp_path / "drive.sqlite", ttl_seconds=-1)
    token = store.issue(
        user_id="usr_a",
        connection_id="gdc_1",
        management_context="company_connection_manage",
    )

    assert (
        store.consume(
            token,
            user_id="usr_a",
            connection_id="gdc_1",
            management_context="company_connection_manage",
        )
        is False
    )


def test_workspace_selection_store_isolated_by_workspace_and_connection(
    tmp_path: Path,
) -> None:
    path = tmp_path / "drive.sqlite"
    a = SqlWorkspaceDriveSelectionStore(path, "ws_a")
    b = SqlWorkspaceDriveSelectionStore(path, "ws_b")

    a.save(
        WorkspaceDriveSelection(
            connection_id="gdc_1",
            folders=(DriveSelectionItem(id="folder-a", name="A"),),
        )
    )
    b.save(
        WorkspaceDriveSelection(
            connection_id="gdc_1",
            folders=(DriveSelectionItem(id="folder-b", name="B"),),
        )
    )

    assert a.load("gdc_1").folders[0].id == "folder-a"
    assert b.load("gdc_1").folders[0].id == "folder-b"


def test_workspace_selection_save_is_canonical_and_idempotent(tmp_path: Path) -> None:
    store = SqlWorkspaceDriveSelectionStore(tmp_path / "drive.sqlite", "ws_a")

    first = store.save(
        WorkspaceDriveSelection(
            connection_id="gdc_1",
            folders=(
                DriveSelectionItem(id="folder-b", name="Folder B"),
                DriveSelectionItem(id="folder-a", name="Folder A"),
                DriveSelectionItem(id="folder-a", name="Folder A"),
            ),
            files=(
                DriveSelectionItem(id="file-2", name="two.md"),
                DriveSelectionItem(id="file-1", name="one.md"),
                DriveSelectionItem(id="file-1", name="one.md"),
            ),
        )
    )
    second = store.save(first)

    assert [item.id for item in second.folders] == ["folder-a", "folder-b"]
    assert [item.id for item in second.files] == ["file-1", "file-2"]


def test_workspace_selection_round_trips_last_sync(tmp_path: Path) -> None:
    store = SqlWorkspaceDriveSelectionStore(tmp_path / "drive.sqlite", "ws_a")

    saved = store.save(
        WorkspaceDriveSelection(
            connection_id="gdc_1",
            last_sync=DriveSyncSnapshot(
                synced_at="2026-11-29T13:00:00+00:00",
                new_count=1,
                updated_count=2,
                unchanged_count=3,
                failed_count=0,
            ),
        )
    )

    assert saved.last_sync is not None
    assert saved.last_sync.updated_count == 2


def test_workspace_selection_clear_is_scoped(tmp_path: Path) -> None:
    store = SqlWorkspaceDriveSelectionStore(tmp_path / "drive.sqlite", "ws_a")
    store.save(
        WorkspaceDriveSelection(
            connection_id="gdc_1",
            folders=(DriveSelectionItem(id="folder-a", name="A"),),
        )
    )
    store.save(
        WorkspaceDriveSelection(
            connection_id="gdc_2",
            folders=(DriveSelectionItem(id="folder-b", name="B"),),
        )
    )

    assert store.clear("gdc_1") is True
    assert store.load("gdc_1") is None
    assert store.load("gdc_2") is not None
