"""Custom role and direct grant mutation guards (#538) — S2."""

from __future__ import annotations

import pytest

from domain.auth.authorization import (
    AssignmentScope,
    CatalogAuthorizationPolicy,
    CustomRoleHolding,
    DirectGrantHolding,
    RoleAssignments,
)
from domain.auth.grant_mutations import (
    GrantMutationDenied,
    RoleInUse,
    assert_can_assign_custom_role,
    assert_can_create_custom_role,
    assert_can_delete_custom_role,
    assert_can_direct_grant,
    assert_can_direct_revoke,
    assert_can_unassign_custom_role,
    assert_can_update_custom_role,
)


def _sys() -> AssignmentScope:
    return AssignmentScope.system()


def _ws(workspace_id: str = "ws_a") -> AssignmentScope:
    return AssignmentScope.workspace(workspace_id)


def test_system_mutation_requires_system_users_manage() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(workspace_roles={"ws_a": "workspace_admin"})
    with pytest.raises(GrantMutationDenied):
        assert_can_create_custom_role(
            policy,
            actor,
            actor_user_id="usr_wa",
            scope=_sys(),
            permissions=("system.settings.manage",),
        )


def test_workspace_mutation_requires_memberships_manage() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(workspace_roles={"ws_a": "member"})
    with pytest.raises(GrantMutationDenied):
        assert_can_create_custom_role(
            policy,
            actor,
            actor_user_id="usr_m",
            scope=_ws(),
            permissions=("project.read",),
        )


def test_workspace_role_cannot_include_system_permission() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(system_roles=("system_admin",))
    with pytest.raises(GrantMutationDenied):
        assert_can_create_custom_role(
            policy,
            actor,
            actor_user_id="usr_admin",
            scope=_ws(),
            permissions=("system.users.manage",),
        )


def test_system_target_delegation_requires_system_scoped_holding() -> None:
    policy = CatalogAuthorizationPolicy()
    # Actor has workspace-scoped system.users.manage via impossible bag — simulate
    # only workspace-scoped custom role that somehow held workspace permission;
    # for system.users.manage they only have it via workspace bag (invalid) fails.
    actor = RoleAssignments(
        custom_roles=(
            CustomRoleHolding(
                role_id="r1",
                role_name="LocalManagers",
                permissions=("workspace.memberships.manage",),
                scope=_ws(),
            ),
        ),
        # No system.users.manage from system scope
    )
    with pytest.raises(GrantMutationDenied):
        assert_can_direct_grant(
            policy,
            actor,
            actor_user_id="usr_a",
            target_user_id="usr_b",
            target_user_active=True,
            permission="system.settings.manage",
            scope=_sys(),
            membership_active=None,
        )


def test_system_admin_may_grant_system_permission() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(system_roles=("system_admin",))
    assert_can_direct_grant(
        policy,
        actor,
        actor_user_id="usr_admin",
        target_user_id="usr_b",
        target_user_active=True,
        permission="system.settings.manage",
        scope=_sys(),
        membership_active=None,
    )


def test_workspace_target_accepts_system_or_exact_workspace_holding() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(system_roles=("system_admin",))
    assert_can_direct_grant(
        policy,
        actor,
        actor_user_id="usr_admin",
        target_user_id="usr_b",
        target_user_active=True,
        permission="project.read",
        scope=_ws(),
        membership_active=True,
    )
    actor_ws = RoleAssignments(workspace_roles={"ws_a": "workspace_admin"})
    assert_can_direct_grant(
        policy,
        actor_ws,
        actor_user_id="usr_wa",
        target_user_id="usr_b",
        target_user_active=True,
        permission="project.read",
        scope=_ws(),
        membership_active=True,
    )


def test_workspace_grant_requires_active_target_membership() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(system_roles=("system_admin",))
    with pytest.raises(GrantMutationDenied):
        assert_can_direct_grant(
            policy,
            actor,
            actor_user_id="usr_admin",
            target_user_id="usr_b",
            target_user_active=True,
            permission="project.read",
            scope=_ws(),
            membership_active=False,
        )


def test_inactive_target_user_denied() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(system_roles=("system_admin",))
    with pytest.raises(GrantMutationDenied):
        assert_can_direct_grant(
            policy,
            actor,
            actor_user_id="usr_admin",
            target_user_id="usr_b",
            target_user_active=False,
            permission="system.settings.manage",
            scope=_sys(),
            membership_active=None,
        )


def test_self_escalation_denied_self_revoke_allowed() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(permission="system.users.manage", scope=_sys()),
            DirectGrantHolding(permission="system.settings.manage", scope=_sys()),
        ),
    )
    with pytest.raises(GrantMutationDenied):
        assert_can_direct_grant(
            policy,
            actor,
            actor_user_id="usr_a",
            target_user_id="usr_a",
            target_user_active=True,
            permission="system.settings.manage",
            scope=_sys(),
            membership_active=None,
        )
    assert_can_direct_revoke(
        policy,
        actor,
        actor_user_id="usr_a",
        target_user_id="usr_a",
        permission="system.settings.manage",
        scope=_sys(),
    )


def test_cannot_grant_permission_actor_does_not_hold() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(permission="system.users.manage", scope=_sys()),
        ),
    )
    with pytest.raises(GrantMutationDenied):
        assert_can_direct_grant(
            policy,
            actor,
            actor_user_id="usr_a",
            target_user_id="usr_b",
            target_user_active=True,
            permission="system.settings.manage",
            scope=_sys(),
            membership_active=None,
        )


def test_delete_role_still_assigned_raises_role_in_use() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(system_roles=("system_admin",))
    with pytest.raises(RoleInUse):
        assert_can_delete_custom_role(
            policy,
            actor,
            actor_user_id="usr_admin",
            scope=_sys(),
            assignment_count=2,
        )


def test_assign_scope_must_equal_role_scope() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(system_roles=("system_admin",))
    with pytest.raises(GrantMutationDenied):
        assert_can_assign_custom_role(
            policy,
            actor,
            actor_user_id="usr_admin",
            target_user_id="usr_b",
            target_user_active=True,
            role_scope=_sys(),
            assignment_scope=_ws(),
            role_permissions=("system.settings.manage",),
            membership_active=True,
        )


def test_update_custom_role_allowed_for_system_admin() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(system_roles=("system_admin",))
    assert_can_update_custom_role(
        policy,
        actor,
        actor_user_id="usr_admin",
        scope=_sys(),
        permissions=("system.settings.manage",),
    )


def test_unassign_self_allowed() -> None:
    policy = CatalogAuthorizationPolicy()
    actor = RoleAssignments(
        custom_roles=(
            CustomRoleHolding(
                role_id="r1",
                role_name="Managers",
                permissions=("system.users.manage",),
                scope=_sys(),
            ),
        ),
    )
    assert_can_unassign_custom_role(
        policy,
        actor,
        actor_user_id="usr_a",
        target_user_id="usr_a",
        role_scope=_sys(),
    )
