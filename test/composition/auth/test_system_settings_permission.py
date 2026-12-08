"""System settings permission helpers (#465)."""

from __future__ import annotations

from pathlib import Path

from composition.auth.authorization import (
    build_authorization_policy,
    load_role_assignments,
)
from composition.auth.system_settings_permission import (
    effective_system_permissions,
    may_manage_system_settings,
)
from infrastructure.auth.sql_store import SqlAuthStore


def test_system_admin_may_manage_system_settings(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    policy = build_authorization_policy()
    assignments = load_role_assignments(store, admin.user_id)
    assert may_manage_system_settings(
        authz_policy=policy, assignments=assignments
    )


def test_workspace_roles_cannot_manage_system_settings(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    policy = build_authorization_policy()
    for username, role in (
        ("wsadmin", "workspace_admin"),
        ("member", "member"),
        ("viewer", "viewer"),
    ):
        user = store.create_user(username, "secret-password")
        store.grant_membership(user.user_id, "ws_a", role=role)
        assignments = load_role_assignments(store, user.user_id)
        assert (
            may_manage_system_settings(
                authz_policy=policy, assignments=assignments
            )
            is False
        )


def test_effective_system_permissions_are_sorted_system_scope_only(
    tmp_path: Path,
) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    policy = build_authorization_policy()
    assignments = load_role_assignments(store, admin.user_id)
    permissions = effective_system_permissions(
        authz_policy=policy, assignments=assignments
    )
    assert permissions == (
        "system.audit.read",
        "system.settings.manage",
        "system.users.manage",
        "system.workspaces.create",
        "system.workspaces.manage",
    )
    assert "workspace.projects.manage" not in permissions
    assert "project.read" not in permissions


def test_workspace_admin_effective_system_permissions_empty(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    user = store.create_user("wsadmin", "secret-password")
    store.grant_membership(user.user_id, "ws_a", role="workspace_admin")
    policy = build_authorization_policy()
    assignments = load_role_assignments(store, user.user_id)
    assert (
        effective_system_permissions(
            authz_policy=policy, assignments=assignments
        )
        == ()
    )
