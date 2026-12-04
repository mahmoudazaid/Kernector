"""Migration 008: expand custom roles to direct grants (#563 S2)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from infrastructure.catalog.sql_schema import apply_migrations, current_schema_version

_AUTH_MIGRATIONS = (
    Path(__file__).resolve().parents[3] / "infrastructure" / "auth" / "migrations"
)


def _copy_migrations_through(tmp_path: Path, max_version: int) -> Path:
    staged = tmp_path / f"migs_to_{max_version}"
    staged.mkdir()
    for path in sorted(_AUTH_MIGRATIONS.glob("*.sql")):
        version = int(path.name.split("_", 1)[0])
        if version <= max_version:
            (staged / path.name).write_text(path.read_text(encoding="utf-8"))
    return staged


def test_migration_008_expands_assignments_and_drops_custom_role_tables(
    tmp_path: Path,
) -> None:
    db = tmp_path / "auth.sqlite"
    staged = _copy_migrations_through(tmp_path, 7)
    apply_migrations(db, migrations_dir=staged)
    assert current_schema_version(db) == 7

    now = "2026-01-01T00:00:00+00:00"
    with sqlite3.connect(db) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        for user_id, username in (("admin", "admin"), ("u_active", "active"), ("u_inactive", "inactive")):
            connection.execute(
                "INSERT INTO auth_users (user_id, username, password_hash, "
                "created_at, updated_at, status) VALUES (?, ?, 'x', ?, ?, 'active')",
                (user_id, username, now, now),
            )
        connection.execute(
            "INSERT INTO auth_workspace_memberships ("
            "principal_id, workspace_id, role, status, created_at, updated_at"
            ") VALUES ('u_active', 'ws_a', 'viewer', 'active', ?, ?), "
            "('u_inactive', 'ws_a', 'member', 'inactive', ?, ?)",
            (now, now, now, now),
        )
        connection.execute(
            "INSERT OR IGNORE INTO auth_workspace_active_schemes "
            "(workspace_id, scheme_id) VALUES ('ws_a', 'scheme_default_v1')"
        )
        # System custom role with assignment
        connection.execute(
            "INSERT INTO auth_custom_roles ("
            "role_id, name, scope_kind, workspace_id, scope_key, permissions_json, "
            "created_at, updated_at"
            ") VALUES ('cr_sys', 'SettingsManagers', 'system', NULL, '', ?, ?, ?)",
            (json.dumps(["system.settings.manage", "project.read"]), now, now),
        )
        connection.execute(
            "INSERT INTO auth_custom_role_assignments ("
            "role_id, principal_id, scope_kind, workspace_id, scope_key, assigned_at"
            ") VALUES ('cr_sys', 'u_active', 'system', NULL, '', ?)",
            (now,),
        )
        # Workspace custom role on active membership
        connection.execute(
            "INSERT INTO auth_custom_roles ("
            "role_id, name, scope_kind, workspace_id, scope_key, permissions_json, "
            "created_at, updated_at"
            ") VALUES ('cr_ws', 'Writers', 'workspace', 'ws_a', 'ws_a', ?, ?, ?)",
            (json.dumps(["project.write", "workspace.projects.manage"]), now, now),
        )
        connection.execute(
            "INSERT INTO auth_custom_role_assignments ("
            "role_id, principal_id, scope_kind, workspace_id, scope_key, assigned_at"
            ") VALUES ('cr_ws', 'u_active', 'workspace', 'ws_a', 'ws_a', ?)",
            (now,),
        )
        # Same workspace role also assigned to inactive membership (still expand)
        connection.execute(
            "INSERT INTO auth_custom_role_assignments ("
            "role_id, principal_id, scope_kind, workspace_id, scope_key, assigned_at"
            ") VALUES ('cr_ws', 'u_inactive', 'workspace', 'ws_a', 'ws_a', ?)",
            (now,),
        )
        # Orphan unassigned role — dropped with no grants
        connection.execute(
            "INSERT INTO auth_custom_roles ("
            "role_id, name, scope_kind, workspace_id, scope_key, permissions_json, "
            "created_at, updated_at"
            ") VALUES ('cr_orphan', 'Unused', 'system', NULL, '', ?, ?, ?)",
            (json.dumps(["system.users.manage"]), now, now),
        )
        # Pre-existing grant — expansion must be idempotent
        connection.execute(
            "INSERT INTO auth_permission_grants ("
            "principal_id, permission, scope_kind, workspace_id, scope_key, granted_at"
            ") VALUES ('u_active', 'system.settings.manage', 'system', NULL, '', ?)",
            (now,),
        )
        # Historical audit row must survive
        connection.execute(
            "INSERT INTO auth_rbac_audit ("
            "event_id, occurred_at, actor_principal_id, action, resource_type, "
            "resource_id, target_principal_id, scope_kind, workspace_id, snapshot_json"
            ") VALUES ('aud_old', ?, 'admin', 'custom_role.create', 'custom_role', "
            "'cr_sys', NULL, 'system', NULL, '{}')",
            (now,),
        )
        connection.commit()

    for path in sorted(_AUTH_MIGRATIONS.glob("*.sql")):
        if int(path.name.split("_", 1)[0]) == 8:
            (staged / path.name).write_text(path.read_text(encoding="utf-8"))
    apply_migrations(db, migrations_dir=staged)
    assert current_schema_version(db) == 8

    with sqlite3.connect(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert "auth_custom_roles" not in tables
        assert "auth_custom_role_assignments" not in tables

        grants = {
            (row[0], row[1], row[2], row[3])
            for row in connection.execute(
                "SELECT principal_id, permission, scope_kind, "
                "COALESCE(workspace_id, '') FROM auth_permission_grants"
            ).fetchall()
        }
        # System role expansion for u_active
        assert ("u_active", "system.settings.manage", "system", "") in grants
        assert ("u_active", "project.read", "system", "") in grants
        # Workspace role expansion for u_active (every perm, incl. scheme-covered)
        assert ("u_active", "project.write", "workspace", "ws_a") in grants
        assert ("u_active", "workspace.projects.manage", "workspace", "ws_a") in grants
        # Inactive membership assignment still expanded
        assert ("u_inactive", "project.write", "workspace", "ws_a") in grants
        assert ("u_inactive", "workspace.projects.manage", "workspace", "ws_a") in grants
        # Orphan role produced no grants
        assert ("u_active", "system.users.manage", "system", "") not in grants

        # Membership roles unchanged
        roles = {
            row[0]: (row[1], row[2])
            for row in connection.execute(
                "SELECT principal_id, role, status FROM auth_workspace_memberships"
            ).fetchall()
        }
        assert roles["u_active"] == ("viewer", "active")
        assert roles["u_inactive"] == ("member", "inactive")

        # One audit row per expanded assignment (3 assignments)
        migrate_events = connection.execute(
            "SELECT actor_principal_id, action, resource_id, target_principal_id "
            "FROM auth_rbac_audit WHERE actor_principal_id = 'system:migration_008' "
            "ORDER BY resource_id, target_principal_id"
        ).fetchall()
        assert len(migrate_events) == 3
        assert all(row[0] == "system:migration_008" for row in migrate_events)

        # Historical audit untouched
        old = connection.execute(
            "SELECT action FROM auth_rbac_audit WHERE event_id = 'aud_old'"
        ).fetchone()
        assert old == ("custom_role.create",)

        # Idempotent: settings.manage still one row
        count = connection.execute(
            "SELECT COUNT(*) FROM auth_permission_grants "
            "WHERE principal_id = 'u_active' AND permission = 'system.settings.manage'"
        ).fetchone()[0]
        assert count == 1
