"""Direct grants evaluation (#538 / #563) — shared evaluator."""

from __future__ import annotations

from domain.auth.authorization import (
    AssignmentScope,
    AuthScope,
    CatalogAuthorizationPolicy,
    DirectGrantHolding,
    PermissionSource,
    RoleAssignments,
    evaluate_effective_permissions,
)
from domain.auth.permissions import (
    DEFAULT_PERMISSION_SCHEME,
    PERMISSION_CATALOG,
    ROLE_PERMISSIONS,
    Permission,
)


def _system() -> AssignmentScope:
    return AssignmentScope.system()


def _workspace(workspace_id: str) -> AssignmentScope:
    return AssignmentScope.workspace(workspace_id)


def test_unregistered_key_denied_even_when_injected_into_assignments() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="not.a.catalog.key",
                scope=_system(),
            ),
        ),
    )
    assert policy.allows(assignments, "not.a.catalog.key", AuthScope.system()) is False
    effective = evaluate_effective_permissions(policy, assignments, AuthScope.system())
    assert "not.a.catalog.key" not in effective


def test_newly_registered_key_auto_granted_to_system_admin_via_catalog() -> None:
    """#509: catalog extension attaches to system_admin without ROLE_PERMISSIONS edit."""
    new_permission: Permission = "system.future.permission"  # type: ignore[assignment]
    policy = CatalogAuthorizationPolicy(
        role_permissions=ROLE_PERMISSIONS,
        catalog=PERMISSION_CATALOG + (new_permission,),
    )
    assignments = RoleAssignments(system_roles=("system_admin",))
    assert policy.allows(assignments, new_permission, AuthScope.system()) is True
    # Non-admin fixed roles are scheme-only; they do not inherit the new key.
    member = RoleAssignments(
        workspace_roles={"ws_a": "member"},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )
    assert policy.allows(member, new_permission, AuthScope.system()) is False


def test_system_audit_read_via_direct_grant_without_system_admin() -> None:
    """ADR 0016 §10: system-scoped grants may confer audit.read (#450)."""
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="system.audit.read",
                scope=_system(),
            ),
        ),
    )
    assert policy.allows(assignments, "system.audit.read", AuthScope.system()) is True


def test_explicit_direct_grant_of_registered_key_allowed_when_scope_compatible() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="system.users.manage",
                scope=_system(),
            ),
        ),
    )
    assert (
        policy.allows(assignments, "system.users.manage", AuthScope.system()) is True
    )


def test_workspace_direct_grant_of_system_permission_fails_closed() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="system.users.manage",
                scope=_workspace("ws_a"),
            ),
        ),
    )
    assert (
        policy.allows(assignments, "system.users.manage", AuthScope.system()) is False
    )


def test_system_scoped_workspace_permission_never_valid_at_system_auth_scope() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="workspace.projects.manage",
                scope=_system(),
            ),
        ),
    )
    assert (
        policy.allows(assignments, "workspace.projects.manage", AuthScope.system())
        is False
    )
    assert (
        policy.allows(
            assignments,
            "workspace.projects.manage",
            AuthScope.workspace("ws_any"),
        )
        is True
    )


def test_system_scoped_project_permission_applies_on_project_auth_scope_only() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="project.read",
                scope=_system(),
            ),
        ),
    )
    assert policy.allows(assignments, "project.read", AuthScope.system()) is False
    assert (
        policy.allows(assignments, "project.read", AuthScope.workspace("ws_a")) is False
    )
    assert (
        policy.allows(assignments, "project.read", AuthScope.project("ws_a", "p1"))
        is True
    )


def test_workspace_scoped_grant_does_not_cross_workspaces() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="workspace.memberships.manage",
                scope=_workspace("ws_a"),
            ),
        ),
    )
    assert (
        policy.allows(
            assignments,
            "workspace.memberships.manage",
            AuthScope.workspace("ws_b"),
        )
        is False
    )
    assert (
        policy.allows(
            assignments,
            "workspace.memberships.manage",
            AuthScope.workspace("ws_a"),
        )
        is True
    )


def test_provenance_dedupes_permission_and_retains_scheme_and_grant_sources() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        workspace_roles={"ws_a": "viewer"},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
        direct_grants=(
            DirectGrantHolding(
                permission="project.read",
                scope=_workspace("ws_a"),
            ),
        ),
    )
    effective = evaluate_effective_permissions(
        policy, assignments, AuthScope.project("ws_a", "p1")
    )
    sources = effective["project.read"]
    types = {source.type for source in sources}
    assert types == {"permission_scheme", "direct_grant"}
    assert PermissionSource(
        type="permission_scheme",
        id=DEFAULT_PERMISSION_SCHEME.scheme_id,
        name="viewer",
        scope=_workspace("ws_a"),
    ) in sources
    assert PermissionSource(
        type="direct_grant",
        id="project.read",
        name=None,
        scope=_workspace("ws_a"),
    ) in sources


def test_allows_matches_shared_evaluator() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="system.users.manage",
                scope=_system(),
            ),
        ),
    )
    effective = evaluate_effective_permissions(policy, assignments, AuthScope.system())
    assert ("system.users.manage" in effective) is policy.allows(
        assignments, "system.users.manage", AuthScope.system()
    )
