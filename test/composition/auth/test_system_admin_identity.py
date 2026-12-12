"""Active System Admin identity helper (#509)."""

from __future__ import annotations

from pathlib import Path

from application.auth.rbac_mutations import RbacMutations
from composition.auth.authorization import (
    build_authorization_policy,
    is_active_system_admin,
    load_role_assignments,
)
from domain.auth.authorization import AssignmentScope, AuthScope
from infrastructure.auth.sql_store import SqlAuthStore


def _mutations(store: SqlAuthStore) -> RbacMutations:
    return RbacMutations(
        open_uow=store.rbac_unit_of_work,
        open_read_uow=store.rbac_read_session,
        policy=build_authorization_policy(),
    )


def test_active_system_admin_is_detected(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    assert is_active_system_admin(store, admin.user_id) is True


def test_member_without_system_admin_is_not_detected(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    member = store.create_user("member", "secret-password")
    store.grant_membership(member.user_id, "ws_a", role="member")
    assert is_active_system_admin(store, member.user_id) is False


def test_delegated_manage_without_system_admin_is_not_detected(tmp_path: Path) -> None:
    """Permission holders are not System Admin identity (#509 Finding 1–2)."""
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-a")
    delegate = store.create_user("delegate", "secret-b")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=delegate.user_id,
        permission="system.workspaces.manage",
        scope=AssignmentScope.system(),
    )
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=delegate.user_id,
        permission="system.users.manage",
        scope=AssignmentScope.system(),
    )
    assert is_active_system_admin(store, delegate.user_id) is False
    assignments = load_role_assignments(store, delegate.user_id)
    policy = build_authorization_policy()
    assert (
        policy.allows(
            assignments,
            "system.workspaces.manage",
            AuthScope.system(),
        )
        is True
    )


def test_disabled_user_with_system_admin_role_is_not_active(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    keeper = store.create_user("keeper", "secret-a")
    admin = store.create_user("admin", "secret-b")
    store.grant_system_admin(keeper.user_id)
    store.grant_system_admin(admin.user_id)
    store.disable_user(admin.user_id)
    assert is_active_system_admin(store, admin.user_id) is False
    assert is_active_system_admin(store, keeper.user_id) is True


def test_revoked_system_admin_is_not_active(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    first = store.create_user("first", "secret-a")
    second = store.create_user("second", "secret-b")
    store.grant_system_admin(first.user_id)
    store.grant_system_admin(second.user_id)
    store.revoke_system_admin(second.user_id)
    assert is_active_system_admin(store, second.user_id) is False
    assert is_active_system_admin(store, first.user_id) is True
