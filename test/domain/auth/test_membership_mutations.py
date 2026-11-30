"""Workspace membership mutations via shared authorization policy (#456)."""

from __future__ import annotations

import pytest

from domain.auth.authorization import (
    AuthScope,
    CatalogAuthorizationPolicy,
    RoleAssignments,
)
from domain.auth.membership_mutations import (
    MembershipMutationDeniedError,
    assert_can_mutate_membership,
    grantable_target_roles,
)


def test_system_admin_may_grant_workspace_admin_member_viewer() -> None:
    assert grantable_target_roles("system_admin") == (
        "workspace_admin",
        "member",
        "viewer",
    )


def test_workspace_admin_may_grant_member_and_viewer_only() -> None:
    assert grantable_target_roles("workspace_admin") == ("member", "viewer")


def test_member_and_viewer_may_grant_nothing() -> None:
    assert grantable_target_roles("member") == ()
    assert grantable_target_roles("viewer") == ()


def test_system_admin_can_set_workspace_admin_in_trusted_workspace() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(system_roles=("system_admin",))
    assert_can_mutate_membership(
        policy,
        assignments,
        trusted_workspace_id="ws_a",
        target_role="workspace_admin",
        actor_user_id="usr_admin",
        target_user_id="usr_other",
    )


def test_workspace_admin_cannot_grant_workspace_admin() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "workspace_admin"})
    with pytest.raises(MembershipMutationDeniedError):
        assert_can_mutate_membership(
            policy,
            assignments,
            trusted_workspace_id="ws_a",
            target_role="workspace_admin",
            actor_user_id="usr_wa",
            target_user_id="usr_other",
        )


def test_workspace_admin_cannot_assign_system_admin_via_membership() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "workspace_admin"})
    with pytest.raises(MembershipMutationDeniedError):
        assert_can_mutate_membership(
            policy,
            assignments,
            trusted_workspace_id="ws_a",
            target_role="system_admin",  # type: ignore[arg-type]
            actor_user_id="usr_wa",
            target_user_id="usr_other",
        )


def test_workspace_admin_cannot_escalate_self() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "member"})
    with pytest.raises(MembershipMutationDeniedError):
        assert_can_mutate_membership(
            policy,
            assignments,
            trusted_workspace_id="ws_a",
            target_role="workspace_admin",
            actor_user_id="usr_self",
            target_user_id="usr_self",
        )


def test_foreign_workspace_mutation_denied() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "workspace_admin"})
    with pytest.raises(MembershipMutationDeniedError):
        assert_can_mutate_membership(
            policy,
            assignments,
            trusted_workspace_id="ws_other",
            target_role="member",
            actor_user_id="usr_wa",
            target_user_id="usr_other",
        )


def test_member_cannot_mutate_memberships() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "member"})
    with pytest.raises(MembershipMutationDeniedError):
        assert_can_mutate_membership(
            policy,
            assignments,
            trusted_workspace_id="ws_a",
            target_role="viewer",
            actor_user_id="usr_m",
            target_user_id="usr_other",
        )


def test_client_supplied_scope_is_ignored_for_permission_check() -> None:
    """Trusted workspace id is the only scope; client claims are not consulted."""
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_trusted": "workspace_admin"})
    # Even if a client claimed ws_other, evaluation uses trusted_workspace_id.
    assert_can_mutate_membership(
        policy,
        assignments,
        trusted_workspace_id="ws_trusted",
        target_role="member",
        actor_user_id="usr_wa",
        target_user_id="usr_other",
    )
    assert (
        policy.allows(
            assignments,
            "workspace.memberships.manage",
            AuthScope.workspace("ws_other"),
        )
        is False
    )


def test_disable_revoke_regrant_use_same_grantable_matrix() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "workspace_admin"})
    for action in ("set", "disable", "revoke", "regrant"):
        assert_can_mutate_membership(
            policy,
            assignments,
            trusted_workspace_id="ws_a",
            target_role="member",
            actor_user_id="usr_wa",
            target_user_id="usr_other",
            action=action,  # type: ignore[arg-type]
        )
    with pytest.raises(MembershipMutationDeniedError):
        assert_can_mutate_membership(
            policy,
            assignments,
            trusted_workspace_id="ws_a",
            target_role="workspace_admin",
            actor_user_id="usr_wa",
            target_user_id="usr_other",
            action="regrant",
        )
