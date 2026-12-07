"""#457 Seam 2: SQL workspace registry and insert-only backfill."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from domain.auth.models import WorkspaceRecord
from infrastructure.auth.sql_store import SqlAuthStore
from infrastructure.catalog.sql_schema import apply_migrations

_MIGRATIONS = (
    Path(__file__).resolve().parents[3]
    / "infrastructure"
    / "auth"
    / "migrations"
)


def _store(tmp_path: Path) -> SqlAuthStore:
    return SqlAuthStore(tmp_path / "auth.sqlite")


def test_open_store_backfills_membership_and_scheme_workspace_ids(
    tmp_path: Path,
) -> None:
    path = tmp_path / "auth.sqlite"
    store = SqlAuthStore(path)
    alice = store.create_user("alice", "secret-a")
    store.grant_membership(alice.user_id, "ws_from_membership")
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO auth_workspace_active_schemes "
            "(workspace_id, scheme_id) VALUES ('ws_from_scheme', 'scheme_default_v1')"
        )
        connection.commit()

    reopened = SqlAuthStore(path)
    listed = reopened.list_workspaces()
    by_id = {row.workspace_id: row for row in listed}
    assert by_id["ws_from_membership"] == WorkspaceRecord(
        workspace_id="ws_from_membership",
        name="ws_from_membership",
        lifecycle="active",
    )
    assert by_id["ws_from_scheme"] == WorkspaceRecord(
        workspace_id="ws_from_scheme",
        name="ws_from_scheme",
        lifecycle="active",
    )


def test_grant_membership_with_projects_registers_workspace_directory(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    store.grant_membership_with_projects(
        alice.user_id, "ws_acme", ("prj_one",), role="member"
    )
    assert store.get_workspace("ws_acme") == WorkspaceRecord(
        workspace_id="ws_acme",
        name="ws_acme",
        lifecycle="active",
    )
    assert any(row.workspace_id == "ws_acme" for row in store.list_workspaces())


def test_insert_only_backfill_preserves_name_and_lifecycle_on_rerun(
    tmp_path: Path,
) -> None:
    path = tmp_path / "auth.sqlite"
    store = SqlAuthStore(path)
    alice = store.create_user("alice", "secret-a")
    store.grant_membership(alice.user_id, "ws_keep")
    store.ensure_workspace_directory_backfill()

    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE auth_workspaces SET name = ?, lifecycle = ? "
            "WHERE workspace_id = ?",
            ("Kept Name", "archived", "ws_keep"),
        )
        connection.execute(
            "INSERT OR IGNORE INTO auth_workspace_active_schemes "
            "(workspace_id, scheme_id) VALUES ('ws_new', 'scheme_default_v1')"
        )
        connection.commit()

    store.ensure_workspace_directory_backfill()
    by_id = {row.workspace_id: row for row in store.list_workspaces()}
    assert by_id["ws_keep"] == WorkspaceRecord(
        workspace_id="ws_keep",
        name="Kept Name",
        lifecycle="archived",
    )
    assert by_id["ws_new"] == WorkspaceRecord(
        workspace_id="ws_new",
        name="ws_new",
        lifecycle="active",
    )


def test_get_workspace_returns_none_when_absent(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert store.get_workspace("missing") is None


def test_migration_010_is_idempotent_via_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "auth.sqlite"
    apply_migrations(path, migrations_dir=_MIGRATIONS)
    apply_migrations(path, migrations_dir=_MIGRATIONS)
    with sqlite3.connect(path) as connection:
        version = connection.execute(
            "SELECT version FROM schema_version LIMIT 1"
        ).fetchone()
    assert version is not None
    assert int(version[0]) >= 10
