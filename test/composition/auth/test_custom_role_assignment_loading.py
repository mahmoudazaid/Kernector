"""Composition load_role_assignments includes custom roles and grants (#538) — S4."""

from __future__ import annotations

import time
from pathlib import Path

from application.auth.rbac_mutations import RbacMutations
from composition.auth.authorization import (
    build_authorization_policy,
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


def test_load_includes_custom_role_and_direct_grant(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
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

    assignments = load_role_assignments(store, target.user_id)
    assert len(assignments.custom_roles) == 1
    assert assignments.custom_roles[0].role_id == role.role_id
    assert assignments.custom_roles[0].permissions == ("system.settings.manage",)
    assert len(assignments.direct_grants) == 1
    assert assignments.direct_grants[0].permission == "system.users.manage"

    policy = build_authorization_policy()
    assert policy.allows(
        assignments, "system.settings.manage", AuthScope.system()
    )
    assert policy.allows(assignments, "system.users.manage", AuthScope.system())


def test_inactive_membership_drops_workspace_custom_role_and_grant(
    tmp_path: Path,
) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-a")
    member = store.create_user("member", "secret-b")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(member.user_id, "ws_a", role="member")
    uc = _mutations(store)
    role = uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.workspace("ws_a"),
        name="Readers",
        permissions=("project.read",),
    )
    uc.assign_custom_role(
        actor_user_id=admin.user_id,
        role_id=role.role_id,
        target_user_id=member.user_id,
    )
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=member.user_id,
        permission="project.write",
        scope=AssignmentScope.workspace("ws_a"),
    )

    active = load_role_assignments(store, member.user_id)
    assert len(active.custom_roles) == 1
    assert len(active.direct_grants) == 1

    store.disable_membership(member.user_id, "ws_a")
    inactive = load_role_assignments(store, member.user_id)
    assert inactive.custom_roles == ()
    assert inactive.direct_grants == ()
    assert inactive.workspace_roles == {}


def test_foreign_workspace_grant_not_loaded_for_other_membership(
    tmp_path: Path,
) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-a")
    member = store.create_user("member", "secret-b")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(member.user_id, "ws_a", role="member")
    store.grant_membership(member.user_id, "ws_b", role="member")
    uc = _mutations(store)
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=member.user_id,
        permission="project.write",
        scope=AssignmentScope.workspace("ws_a"),
    )
    store.revoke_membership(member.user_id, "ws_a")

    assignments = load_role_assignments(store, member.user_id)
    assert "ws_b" in assignments.workspace_roles
    assert assignments.direct_grants == ()
    policy = build_authorization_policy()
    assert (
        policy.allows(
            assignments, "project.write", AuthScope.project("ws_a", "p1")
        )
        is False
    )


def test_load_role_assignments_does_not_wait_on_write_lock(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    user = store.create_user("alice", "secret-a")
    with store.rbac_unit_of_work():
        started = time.perf_counter()
        assignments = load_role_assignments(store, user.user_id)
        elapsed = time.perf_counter() - started
    assert assignments.system_roles == ()
    assert elapsed < 1.0
