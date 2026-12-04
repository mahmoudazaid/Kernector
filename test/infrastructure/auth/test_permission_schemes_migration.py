"""Permission schemes persistence and migration 007 (#563 S3)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from domain.auth.authorization import AssignmentScope
from domain.auth.permissions import (
    DEFAULT_PERMISSION_SCHEME,
    DEFAULT_PERMISSION_SCHEME_ID,
    DEFAULT_SCHEME_MEMBER_PERMISSIONS,
    DEFAULT_SCHEME_VIEWER_PERMISSIONS,
    DEFAULT_SCHEME_WORKSPACE_ADMIN_PERMISSIONS,
)
from application.auth.rbac_mutations import RbacMutations
from composition.auth.authorization import build_authorization_policy
from infrastructure.auth.sql_store import SqlAuthStore
from infrastructure.catalog.sql_schema import apply_migrations, current_schema_version

_AUTH_MIGRATIONS = (
    Path(__file__).resolve().parents[3] / "infrastructure" / "auth" / "migrations"
)


def _store(tmp_path: Path) -> SqlAuthStore:
    return SqlAuthStore(tmp_path / "auth.sqlite")


def _mutations(store: SqlAuthStore) -> RbacMutations:
    return RbacMutations(
        open_uow=store.rbac_unit_of_work,
        policy=build_authorization_policy(),
    )


def _bindings_by_role(connection: sqlite3.Connection, scheme_id: str) -> dict[str, set[str]]:
    rows = connection.execute(
        "SELECT role_key, permission FROM auth_permission_scheme_bindings "
        "WHERE scheme_id = ?",
        (scheme_id,),
    ).fetchall()
    out: dict[str, set[str]] = {}
    for role_key, permission in rows:
        out.setdefault(role_key, set()).add(permission)
    return out


def test_migration_007_seeds_default_scheme_matching_domain_literal(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    assert current_schema_version(store._path) >= 7  # noqa: SLF001
    with sqlite3.connect(store._path) as connection:  # noqa: SLF001
        schemes = connection.execute(
            "SELECT scheme_id, name FROM auth_permission_schemes"
        ).fetchall()
        assert schemes == [
            (DEFAULT_PERMISSION_SCHEME_ID, DEFAULT_PERMISSION_SCHEME.name)
        ]
        by_role = _bindings_by_role(connection, DEFAULT_PERMISSION_SCHEME_ID)
    assert by_role["workspace_admin"] == set(DEFAULT_SCHEME_WORKSPACE_ADMIN_PERMISSIONS)
    assert by_role["member"] == set(DEFAULT_SCHEME_MEMBER_PERMISSIONS)
    assert by_role["viewer"] == set(DEFAULT_SCHEME_VIEWER_PERMISSIONS)


def test_grant_membership_inserts_active_scheme_row(tmp_path: Path) -> None:
    store = _store(tmp_path)
    user = store.create_user("alice", "secret-a")
    store.grant_membership(user.user_id, "ws_new", role="member")
    with sqlite3.connect(store._path) as connection:  # noqa: SLF001
        row = connection.execute(
            "SELECT scheme_id FROM auth_workspace_active_schemes "
            "WHERE workspace_id = ?",
            ("ws_new",),
        ).fetchone()
    assert row is not None
    assert row[0] == DEFAULT_PERMISSION_SCHEME_ID


def test_grant_membership_with_projects_inserts_active_scheme_row(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    user = store.create_user("bob", "secret-b")
    store.grant_membership_with_projects(
        user.user_id, "ws_projects", ("proj_1",), role="viewer"
    )
    with sqlite3.connect(store._path) as connection:  # noqa: SLF001
        row = connection.execute(
            "SELECT scheme_id FROM auth_workspace_active_schemes "
            "WHERE workspace_id = ?",
            ("ws_projects",),
        ).fetchone()
    assert row is not None
    assert row[0] == DEFAULT_PERMISSION_SCHEME_ID


def test_backfill_covers_workspace_ids_from_memberships_and_grants(
    tmp_path: Path,
) -> None:
    """Apply migrations through 006, seed workspace ids, then apply 007."""
    db = tmp_path / "staged.sqlite"
    staged = tmp_path / "migs"
    staged.mkdir()
    for path in sorted(_AUTH_MIGRATIONS.glob("*.sql")):
        version = int(path.name.split("_", 1)[0])
        if version <= 6:
            (staged / path.name).write_text(path.read_text(encoding="utf-8"))
    apply_migrations(db, migrations_dir=staged)

    with sqlite3.connect(db) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        now = "2026-01-01T00:00:00+00:00"
        connection.execute(
            "INSERT INTO auth_users (user_id, username, password_hash, "
            "created_at, updated_at, status) VALUES ('u1', 'u1', 'x', ?, ?, 'active')",
            (now, now),
        )
        for workspace_id in ("ws_mem", "ws_proj", "ws_grant", "ws_role", "ws_assign"):
            connection.execute(
                "INSERT INTO auth_workspace_memberships ("
                "principal_id, workspace_id, role, status, created_at, updated_at"
                ") VALUES ('u1', ?, 'member', 'active', ?, ?)",
                (workspace_id, now, now),
            )
        connection.execute(
            "INSERT INTO auth_project_grants ("
            "principal_id, workspace_id, project_id, status, created_at, updated_at"
            ") VALUES ('u1', 'ws_proj', 'p1', 'active', ?, ?)",
            (now, now),
        )
        connection.execute(
            "INSERT INTO auth_permission_grants ("
            "principal_id, permission, scope_kind, workspace_id, scope_key, granted_at"
            ") VALUES ('u1', 'project.read', 'workspace', 'ws_grant', 'ws_grant', ?)",
            (now,),
        )
        connection.execute(
            "INSERT INTO auth_custom_roles ("
            "role_id, name, scope_kind, workspace_id, scope_key, permissions_json, "
            "created_at, updated_at"
            ") VALUES ('cr1', 'Readers', 'workspace', 'ws_role', 'ws_role', ?, ?, ?)",
            (json.dumps(["project.read"]), now, now),
        )
        connection.execute(
            "INSERT INTO auth_custom_role_assignments ("
            "role_id, principal_id, scope_kind, workspace_id, scope_key, assigned_at"
            ") VALUES ('cr1', 'u1', 'workspace', 'ws_assign', 'ws_assign', ?)",
            (now,),
        )
        connection.commit()

    for path in sorted(_AUTH_MIGRATIONS.glob("*.sql")):
        version = int(path.name.split("_", 1)[0])
        if version == 7:
            (staged / path.name).write_text(path.read_text(encoding="utf-8"))
    apply_migrations(db, migrations_dir=staged)

    with sqlite3.connect(db) as connection:
        rows = {
            row[0]
            for row in connection.execute(
                "SELECT workspace_id FROM auth_workspace_active_schemes"
            ).fetchall()
        }
    assert rows == {"ws_mem", "ws_proj", "ws_grant", "ws_role", "ws_assign"}


def test_load_assignments_reads_persisted_scheme_not_hardcoded_only(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    user = store.create_user("carol", "secret-c")
    store.grant_membership(user.user_id, "ws_persist", role="member")

    with sqlite3.connect(store._path) as connection:  # noqa: SLF001
        connection.execute(
            "DELETE FROM auth_permission_scheme_bindings "
            "WHERE scheme_id = ? AND role_key = 'member'",
            (DEFAULT_PERMISSION_SCHEME_ID,),
        )
        connection.execute(
            "INSERT INTO auth_permission_scheme_bindings "
            "(scheme_id, role_key, permission) VALUES (?, 'member', 'project.read')",
            (DEFAULT_PERMISSION_SCHEME_ID,),
        )
        connection.commit()

    with store.rbac_read_session() as uow:
        assignments = uow.load_assignments(user.user_id)

    scheme = assignments.workspace_schemes["ws_persist"]
    assert scheme.scheme_id == DEFAULT_PERMISSION_SCHEME_ID
    assert scheme.permissions_for("member") == ("project.read",)


def test_inactive_membership_still_suppresses_scheme_from_assignments(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    member = store.create_user("member", "secret-b")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(member.user_id, "ws_a", role="member")
    store.revoke_membership(member.user_id, "ws_a")

    with store.rbac_read_session() as uow:
        assignments = uow.load_assignments(member.user_id)

    assert "ws_a" not in assignments.workspace_roles
    assert "ws_a" not in assignments.workspace_schemes
