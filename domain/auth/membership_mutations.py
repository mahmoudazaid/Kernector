"""Authorize workspace membership mutations through the shared policy (#456)."""

from __future__ import annotations

from typing import Literal

from domain.auth.authorization import AuthScope, AuthorizationPolicy, RoleAssignments
from domain.auth.permissions import Role, WorkspaceRole

MembershipMutationAction = Literal["set", "disable", "revoke", "regrant"]

_GRANTABLE: dict[Role, tuple[WorkspaceRole, ...]] = {
    "system_admin": ("workspace_admin", "member", "viewer"),
    "workspace_admin": ("member", "viewer"),
    "member": (),
    "viewer": (),
}


class MembershipMutationDenied(PermissionError):
    """Actor may not perform the membership mutation in the trusted workspace."""


def grantable_target_roles(actor_role: Role) -> tuple[WorkspaceRole, ...]:
    """Return roles *actor_role* may grant or restore via membership APIs."""
    return _GRANTABLE.get(actor_role, ())


def _actor_effective_role(
    assignments: RoleAssignments, trusted_workspace_id: str
) -> Role | None:
    if "system_admin" in assignments.system_roles:
        return "system_admin"
    workspace_role = assignments.workspace_roles.get(trusted_workspace_id)
    return workspace_role


def assert_can_mutate_membership(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    trusted_workspace_id: str,
    target_role: str,
    actor_user_id: str,
    target_user_id: str,
    action: MembershipMutationAction = "set",
    existing_role: str | None = None,
) -> None:
    """Raise ``MembershipMutationDenied`` when the mutation is not allowed.

    Uses trusted workspace scope only. ``target_role`` for disable/revoke is the
    role being operated on (regrant restores only grantable targets). For
    ``set``/``regrant`` on an existing row, *existing_role* must also be
    grantable so an actor cannot demote a role they may not manage.
    """
    del action  # same matrix for set/disable/revoke/regrant
    scope = AuthScope.workspace(trusted_workspace_id)
    if not policy.allows(assignments, "workspace.memberships.manage", scope):
        raise MembershipMutationDenied("membership mutation not permitted")

    if target_role == "system_admin" or existing_role == "system_admin":
        raise MembershipMutationDenied(
            "cannot assign system_admin via workspace membership"
        )

    actor_role = _actor_effective_role(assignments, trusted_workspace_id)
    if actor_role is None:
        raise MembershipMutationDenied("membership mutation not permitted")

    allowed = grantable_target_roles(actor_role)
    if existing_role is not None and existing_role not in allowed:
        raise MembershipMutationDenied(
            "existing membership role is not grantable by actor"
        )
    if target_role not in allowed:
        raise MembershipMutationDenied(
            f"role {target_role} is not grantable by {actor_role}"
        )

    if (
        actor_user_id == target_user_id
        and target_role == "workspace_admin"
        and actor_role != "system_admin"
    ):
        raise MembershipMutationDenied("cannot escalate own workspace role")
