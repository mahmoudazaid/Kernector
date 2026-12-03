"""Custom roles, direct grants, audit, and RBAC UoW (#538) — S3."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.auth.authorization import AssignmentScope
from domain.auth.grant_mutations import RbacConflictError, RoleInUse
from infrastructure.auth.sql_store import SqlAuthStore
from application.auth.rbac_mutations import RbacMutations
from composition.auth.authorization import build_authorization_policy


def _store(tmp_path: Path) -> SqlAuthStore:
    return SqlAuthStore(tmp_path / "auth.sqlite")


def _mutations(store: SqlAuthStore) -> RbacMutations:
    return RbacMutations(
        open_uow=store.rbac_unit_of_work,
        policy=build_authorization_policy(),
    )


def test_create_custom_role_and_audit_on_transition(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    role = uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.system(),
        name="SettingsManagers",
        permissions=("system.settings.manage",),
    )
    assert role.name == "SettingsManagers"
    assert role.permissions == ("system.settings.manage",)
    with store.rbac_unit_of_work() as uow:
        events = uow.list_audit_events()
        listed = uow.list_custom_roles(AssignmentScope.system())
    assert len(listed) == 1
    assert events[0].action == "custom_role.create"
    assert events[0].actor_principal_id == admin.user_id
    assert events[0].resource_id == role.role_id


def test_idempotent_grant_does_not_duplicate_or_audit(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("target", "secret-b")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    first = uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=target.user_id,
        permission="system.settings.manage",
        scope=AssignmentScope.system(),
    )
    second = uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=target.user_id,
        permission="system.settings.manage",
        scope=AssignmentScope.system(),
    )
    assert first == second
    with store.rbac_unit_of_work() as uow:
        events = [e for e in uow.list_audit_events() if e.action == "permission.grant"]
        assignments = uow.load_assignments(target.user_id)
    assert len(events) == 1
    assert len(assignments.direct_grants) == 1


def test_delete_role_in_use_raises_without_delete(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("target", "secret-b")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    role = uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.system(),
        name="UserManagers",
        permissions=("system.users.manage",),
    )
    uc.assign_custom_role(
        actor_user_id=admin.user_id,
        role_id=role.role_id,
        target_user_id=target.user_id,
    )
    with pytest.raises(RoleInUse):
        uc.delete_custom_role(actor_user_id=admin.user_id, role_id=role.role_id)
    with store.rbac_unit_of_work() as uow:
        assert uow.get_custom_role(role.role_id) is not None


def test_workspace_grant_ignored_when_membership_inactive(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    member = store.create_user("member", "secret-b")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(member.user_id, "ws_a", role="member")
    uc = _mutations(store)
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=member.user_id,
        permission="project.read",
        scope=AssignmentScope.workspace("ws_a"),
    )
    store.disable_membership(member.user_id, "ws_a")
    with store.rbac_unit_of_work() as uow:
        assignments = uow.load_assignments(member.user_id)
    assert assignments.direct_grants == ()


def test_audit_survives_role_deletion(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    role = uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.system(),
        name="Temp",
        permissions=("system.settings.manage",),
    )
    uc.delete_custom_role(actor_user_id=admin.user_id, role_id=role.role_id)
    with store.rbac_unit_of_work() as uow:
        events = uow.list_audit_events()
        assert uow.get_custom_role(role.role_id) is None
    actions = {e.action for e in events}
    assert "custom_role.create" in actions
    assert "custom_role.delete" in actions


def test_duplicate_role_name_in_scope_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.system(),
        name="Dup",
        permissions=("system.settings.manage",),
    )
    with pytest.raises(RbacConflictError):
        uc.create_custom_role(
            actor_user_id=admin.user_id,
            scope=AssignmentScope.system(),
            name="Dup",
            permissions=("system.users.manage",),
        )


def test_count_enabled_system_admins_unaffected_by_custom_roles(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    store.grant_system_admin(admin.user_id)
    before = store.count_enabled_system_admins()
    uc = _mutations(store)
    uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.system(),
        name="Extra",
        permissions=("system.users.manage",),
    )
    assert store.count_enabled_system_admins() == before == 1


def test_delete_user_clears_custom_role_assignment_and_permission_grant(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("target", "secret-b")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    role = uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.system(),
        name="SettingsManagers",
        permissions=("system.settings.manage",),
    )
    uc.assign_custom_role(
        actor_user_id=admin.user_id,
        role_id=role.role_id,
        target_user_id=target.user_id,
    )
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=target.user_id,
        permission="system.users.manage",
        scope=AssignmentScope.system(),
    )

    assert store.delete_user(target.user_id) is True
    assert store.get_user(target.user_id) is None
    with store.rbac_read_session() as uow:
        assignments = uow.load_assignments(target.user_id)
    assert assignments.custom_roles == ()
    assert assignments.direct_grants == ()
    # Custom role definition remains; only the principal's rows are removed.
    with store.rbac_read_session() as uow:
        assert uow.get_custom_role(role.role_id) is not None
        assert uow.count_role_assignments(role.role_id) == 0
