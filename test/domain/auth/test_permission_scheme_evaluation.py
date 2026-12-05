"""Permission-scheme evaluation for workspace membership roles (#563 S1)."""

from __future__ import annotations

from domain.auth.authorization import (
    AssignmentScope,
    AuthScope,
    CatalogAuthorizationPolicy,
    PermissionScheme,
    RoleAssignments,
    SchemeBinding,
    evaluate_effective_permissions,
)
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME


def test_viewer_scheme_grants_project_read_with_permission_scheme_provenance() -> None:
    """Membership role + active scheme → scheme provenance, not fixed_role."""
    policy = CatalogAuthorizationPolicy()
    scheme = DEFAULT_PERMISSION_SCHEME
    assignments = RoleAssignments(
        workspace_roles={"ws_a": "viewer"},
        workspace_schemes={"ws_a": scheme},
    )
    effective = evaluate_effective_permissions(
        policy, assignments, AuthScope.project("ws_a", "prj_1")
    )
    assert "project.read" in effective
    sources = effective["project.read"]
    assert len(sources) == 1
    source = sources[0]
    assert source.type == "permission_scheme"
    assert source.id == scheme.scheme_id
    assert source.name == "viewer"
    assert source.scope == AssignmentScope.workspace("ws_a")
    assert "project.write" not in effective


def test_membership_without_scheme_is_default_deny() -> None:
    """Active membership with no active-scheme row contributes no permissions."""
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "workspace_admin"})
    assert (
        policy.allows(
            assignments,
            "workspace.projects.manage",
            AuthScope.workspace("ws_a"),
        )
        is False
    )
    assert (
        policy.allows(
            assignments, "project.read", AuthScope.project("ws_a", "prj_1")
        )
        is False
    )


def test_scheme_for_workspace_a_never_contributes_in_workspace_b() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        workspace_roles={"ws_a": "workspace_admin"},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )
    assert (
        policy.allows(
            assignments,
            "workspace.projects.manage",
            AuthScope.workspace("ws_b"),
        )
        is False
    )


def test_system_admin_still_from_fixed_matrix_not_scheme() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(system_roles=("system_admin",))
    effective = evaluate_effective_permissions(
        policy, assignments, AuthScope.system()
    )
    assert "system.users.manage" in effective
    sources = effective["system.users.manage"]
    assert sources[0].type == "fixed_role"
    assert sources[0].id == "system_admin"


def test_default_scheme_literals_match_locked_workspace_grants() -> None:
    """Same literals formerly on ROLE_PERMISSIONS workspace rows (#563)."""
    scheme = DEFAULT_PERMISSION_SCHEME
    assert scheme.permissions_for("workspace_admin") == (
        "workspace.memberships.manage",
        "workspace.projects.manage",
        "workspace.ai_settings.manage",
        "workspace.connectors.manage",
        "project.read",
        "project.write",
    )
    assert scheme.permissions_for("member") == ("project.read", "project.write")
    assert scheme.permissions_for("viewer") == ("project.read",)


def test_workspace_admin_scheme_grants_manage_and_project_write() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        workspace_roles={"ws_a": "workspace_admin"},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )
    assert (
        policy.allows(
            assignments,
            "workspace.memberships.manage",
            AuthScope.workspace("ws_a"),
        )
        is True
    )
    assert (
        policy.allows(
            assignments, "project.write", AuthScope.project("ws_a", "prj_1")
        )
        is True
    )
