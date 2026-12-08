"""Migration 011: created_by_user_id + lifecycle audit (#583)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from infrastructure.auth.sql_store import SqlAuthStore
from infrastructure.catalog.sql_schema import apply_migrations, current_schema_version

_MIGRATIONS = (
    Path(__file__).resolve().parents[3]
    / "infrastructure"
    / "auth"
    / "migrations"
)


def test_migration_011_adds_nullable_created_by_and_lifecycle_audit(
    tmp_path: Path,
) -> None:
    path = tmp_path / "auth.sqlite"
    store = SqlAuthStore(path)
    alice = store.create_user("alice", "secret-a")
    store.grant_membership(alice.user_id, "ws_legacy")

    apply_migrations(path, migrations_dir=_MIGRATIONS)
    assert current_schema_version(path) >= 11

    with sqlite3.connect(path) as connection:
        created_by = connection.execute(
            "SELECT created_by_user_id FROM auth_workspaces "
            "WHERE workspace_id = ?",
            ("ws_legacy",),
        ).fetchone()
        assert created_by is not None
        assert created_by[0] is None

        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(auth_workspace_lifecycle_audit)"
            ).fetchall()
        }
        assert columns >= {
            "event_id",
            "occurred_at",
            "actor_user_id",
            "action",
            "workspace_id",
            "outcome",
            "detail_code",
        }

        connection.execute(
            "INSERT INTO auth_workspace_lifecycle_audit ("
            "event_id, occurred_at, actor_user_id, action, workspace_id, "
            "outcome, detail_code"
            ") VALUES ("
            "'evt_1', '2026-01-01T00:00:00.000Z', 'u1', 'workspace.create', "
            "NULL, 'denied', 'forbidden')"
        )
        connection.commit()
