"""Apply workspace membership mutations after shared-policy authorization (#456)."""

from __future__ import annotations

from typing import Literal

from domain.auth.authorization import AuthorizationPolicy, RoleAssignments
from domain.auth.membership_mutations import (
    MembershipMutationDenied,
    assert_can_mutate_membership,
)
from domain.auth.models import WorkspaceMembership
from domain.auth.ports import MembershipStore

MembershipAction = Literal["set", "disable", "revoke", "regrant"]


def mutate_workspace_membership(
    *,
    store: MembershipStore,
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    trusted_workspace_id: str,
    actor_user_id: str,
    target_user_id: str,
    action: MembershipAction,
    target_role: str = "member",
) -> WorkspaceMembership | bool:
    """Authorize then apply set/disable/revoke/regrant for one membership."""
    existing = store.get_membership(target_user_id, trusted_workspace_id)
    role_for_check = target_role
    if action in ("disable", "revoke") and existing is not None:
        role_for_check = existing.role
    if action == "regrant" and existing is not None and target_role == "member":
        # Regrant restores the requested role (default member).
        role_for_check = target_role

    assert_can_mutate_membership(
        policy,
        assignments,
        trusted_workspace_id=trusted_workspace_id,
        target_role=role_for_check,
        actor_user_id=actor_user_id,
        target_user_id=target_user_id,
        action=action,
    )

    if action == "set":
        if existing is None:
            return store.grant_membership(
                target_user_id, trusted_workspace_id, role=target_role
            )
        return store.set_membership_role(
            target_user_id, trusted_workspace_id, target_role
        )
    if action == "regrant":
        return store.grant_membership(
            target_user_id, trusted_workspace_id, role=target_role
        )
    if action == "disable":
        return store.disable_membership(target_user_id, trusted_workspace_id)
    if action == "revoke":
        return store.revoke_membership(target_user_id, trusted_workspace_id)
    raise MembershipMutationDenied(f"unknown action {action!r}")
