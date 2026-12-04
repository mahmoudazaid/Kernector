"""Direct-grant mutation guards (#538 / #563)."""

from __future__ import annotations

import pytest

from domain.auth.authorization import (
    AssignmentScope,
    CatalogAuthorizationPolicy,
    DirectGrantHolding,
    RoleAssignments,
)
from domain.auth.grant_mutations import (
    GrantMutationDenied,
    actor_holds_for_delegation,
    assert_can_direct_grant,
    assert_can_direct_revoke,
)
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME


def _sys() -> AssignmentScope:
    return AssignmentScope.system()


def _ws(workspace_id: str = "ws_a") -> AssignmentScope:
    return AssignmentScope.workspace(workspace_id)


def _ws_admin(workspace_id: str = "ws_a") -> RoleAssignments:
    return RoleAssignments(
        workspace_roles={workspace_id: "workspace_admin"},
        workspace_schemes={workspace_id: DEFAULT_PERMISSION_SCHEME},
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
    actor_ws = _ws_admin()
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


def test_workspace_admin_delegates_via_scheme_not_role_permissions() -> None:
    """Delegation for workspace roles is scheme-derived (#563 S1)."""
    policy = CatalogAuthorizationPolicy()
    actor = _ws_admin()
    assert (
        actor_holds_for_delegation(
            policy, actor, "project.read", target_scope=_ws()
        )
        is True
    )
    assert (
        actor_holds_for_delegation(
            policy, actor, "workspace.projects.manage", target_scope=_ws()
        )
        is True
    )
    # Without an active scheme, workspace_admin holds nothing to delegate.
    bare = RoleAssignments(workspace_roles={"ws_a": "workspace_admin"})
    assert (
        actor_holds_for_delegation(
            policy, bare, "project.read", target_scope=_ws()
        )
        is False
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
