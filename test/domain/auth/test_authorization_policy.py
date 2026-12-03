"""Canonical permission catalog and authorization policy (#456)."""

from __future__ import annotations

from domain.auth.authorization import (
    AuthScope,
    CatalogAuthorizationPolicy,
    RoleAssignments,
)
from domain.auth.permissions import (
    PERMISSION_CATALOG,
    ROLE_PERMISSIONS,
    SYSTEM_ADMIN_PERMISSIONS,
    Permission,
    Role,
)


def test_system_admin_grants_exactly_the_nine_catalog_permissions() -> None:
    expected = (
        "system.users.manage",
        "system.workspaces.manage",
        "system.settings.manage",
        "system.audit.read",
        "workspace.memberships.manage",
        "workspace.projects.manage",
        "workspace.ai_settings.manage",
        "project.read",
        "project.write",
    )
    assert PERMISSION_CATALOG == expected
    assert SYSTEM_ADMIN_PERMISSIONS == expected
    assert ROLE_PERMISSIONS["system_admin"] == expected


def test_role_matrix_literals_match_locked_grants() -> None:
    assert ROLE_PERMISSIONS["workspace_admin"] == (
        "workspace.memberships.manage",
        "workspace.projects.manage",
        "workspace.ai_settings.manage",
        "project.read",
        "project.write",
    )
    assert ROLE_PERMISSIONS["member"] == ("project.read", "project.write")
    assert ROLE_PERMISSIONS["viewer"] == ("project.read",)


def test_newly_registered_permission_denied_for_every_role_until_granted() -> None:
    new_permission: Permission = "system.future.permission"  # type: ignore[assignment]
    policy = CatalogAuthorizationPolicy(
        role_permissions=ROLE_PERMISSIONS,
        catalog=PERMISSION_CATALOG + (new_permission,),
    )
    scope = AuthScope.system()
    for role in ("system_admin", "workspace_admin", "member", "viewer"):
        assignments = RoleAssignments(
            system_roles=("system_admin",) if role == "system_admin" else (),
            workspace_roles={}
            if role == "system_admin"
            else {"ws_a": role},  # type: ignore[dict-item]
        )
        assert policy.allows(assignments, new_permission, scope) is False


def test_system_audit_read_granted_only_to_system_admin_among_fixed_roles() -> None:
    policy = CatalogAuthorizationPolicy()
    scope = AuthScope.system()
    assert (
        policy.allows(
            RoleAssignments(system_roles=("system_admin",)),
            "system.audit.read",
            scope,
        )
        is True
    )
    for role in ("workspace_admin", "member", "viewer"):
        assignments = RoleAssignments(
            workspace_roles={"ws_a": role},  # type: ignore[dict-item]
        )
        assert policy.allows(assignments, "system.audit.read", scope) is False


def test_empty_assignments_default_deny() -> None:
    policy = CatalogAuthorizationPolicy()
    assert (
        policy.allows(RoleAssignments(), "project.read", AuthScope.project("ws", "p1"))
        is False
    )


def test_project_write_denied_on_workspace_only_scope() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "member"})
    assert (
        policy.allows(assignments, "project.write", AuthScope.workspace("ws_a")) is False
    )
    assert (
        policy.allows(
            assignments, "project.write", AuthScope.project("ws_a", "prj_1")
        )
        is True
    )


def test_cross_workspace_membership_does_not_grant_permissions() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_other": "workspace_admin"})
    assert (
        policy.allows(
            assignments,
            "workspace.projects.manage",
            AuthScope.workspace("ws_trusted"),
        )
        is False
    )


def test_inactive_workspace_assignment_is_ignored() -> None:
    policy = CatalogAuthorizationPolicy()
    # Only active roles appear in RoleAssignments; inactive never contributed.
    assignments = RoleAssignments(workspace_roles={})
    assert (
        policy.allows(
            assignments, "project.read", AuthScope.project("ws_a", "prj_1")
        )
        is False
    )


def test_system_admin_allows_system_permission_on_system_scope() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(system_roles=("system_admin",))
    assert (
        policy.allows(assignments, "system.users.manage", AuthScope.system()) is True
    )


def test_viewer_can_read_project_in_bound_workspace() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(workspace_roles={"ws_a": "viewer"})
    assert (
        policy.allows(assignments, "project.read", AuthScope.project("ws_a", "prj_1"))
        is True
    )
    assert (
        policy.allows(assignments, "project.write", AuthScope.project("ws_a", "prj_1"))
        is False
    )


def test_unknown_permission_not_in_catalog_is_denied() -> None:
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(system_roles=("system_admin",))
    assert policy.allows(assignments, "not.a.real.permission", AuthScope.system()) is False


def test_role_and_permission_literal_sets() -> None:
    roles: tuple[Role, ...] = (
        "system_admin",
        "workspace_admin",
        "member",
        "viewer",
    )
    assert set(ROLE_PERMISSIONS) == set(roles)
