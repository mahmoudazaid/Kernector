"""Canonical permission catalog and authorization policy (#456, #563)."""

from __future__ import annotations

import pytest

from domain.auth.authorization import (
    AssignmentScope,
    AuthScope,
    CatalogAuthorizationPolicy,
    DirectGrantHolding,
    RoleAssignments,
)
from domain.auth.permissions import (
    DEFAULT_PERMISSION_SCHEME,
    DEFAULT_SCHEME_MEMBER_PERMISSIONS,
    DEFAULT_SCHEME_VIEWER_PERMISSIONS,
    PERMISSION_CATALOG,
    ROLE_PERMISSIONS,
    SYSTEM_ADMIN_PERMISSIONS,
    Permission,
)


def test_system_admin_grants_exactly_the_catalog_permissions() -> None:
    expected = (
        "system.users.manage",
        "system.workspaces.manage",
        "system.workspaces.create",
        "system.settings.manage",
        "system.audit.read",
        "workspace.memberships.manage",
        "workspace.projects.manage",
        "workspace.ai_settings.manage",
        "workspace.connectors.manage",
        "project.read",
        "project.write",
    )
    assert PERMISSION_CATALOG == expected
    # #509: System Admin grants are catalog-derived (same object).
    assert SYSTEM_ADMIN_PERMISSIONS is PERMISSION_CATALOG
    assert ROLE_PERMISSIONS["system_admin"] is PERMISSION_CATALOG
    assert SYSTEM_ADMIN_PERMISSIONS == expected
    assert ROLE_PERMISSIONS["system_admin"] == expected


def test_system_workspaces_create_is_inherited_by_system_admin_only() -> None:
    """#583 defines create; workspace_admin must not inherit it via the default scheme."""
    policy = CatalogAuthorizationPolicy()
    scope = AuthScope.system()
    assert (
        policy.allows(
            RoleAssignments(system_roles=("system_admin",)),
            "system.workspaces.create",
            scope,
        )
        is True
    )
    for role in ("workspace_admin", "member", "viewer"):
        assignments = RoleAssignments(
            workspace_roles={"ws_a": role},  # type: ignore[dict-item]
            workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
        )
        assert policy.allows(assignments, "system.workspaces.create", scope) is False


def test_system_workspaces_manage_does_not_imply_create() -> None:
    """Direct manage grant alone must not authorize workspace creation (#583/#588)."""
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        direct_grants=(
            DirectGrantHolding(
                permission="system.workspaces.manage",
                scope=AssignmentScope.system(),
            ),
        ),
    )
    assert (
        policy.allows(assignments, "system.workspaces.manage", AuthScope.system())
        is True
    )
    assert (
        policy.allows(assignments, "system.workspaces.create", AuthScope.system())
        is False
    )


def test_fixed_role_matrix_is_system_admin_only() -> None:
    """Workspace roles left ROLE_PERMISSIONS; they live on the default scheme (#563)."""
    assert set(ROLE_PERMISSIONS) == {"system_admin"}
    assert "workspace_admin" not in ROLE_PERMISSIONS
    assert "member" not in ROLE_PERMISSIONS
    assert "viewer" not in ROLE_PERMISSIONS


def test_default_scheme_workspace_admin_includes_connectors_manage() -> None:
    assert DEFAULT_PERMISSION_SCHEME.permissions_for("workspace_admin") == (
        "workspace.memberships.manage",
        "workspace.projects.manage",
        "workspace.ai_settings.manage",
        "workspace.connectors.manage",
        "project.read",
        "project.write",
    )


def test_newly_registered_permission_allowed_for_system_admin_without_role_list_edit() -> None:
    """#509: catalog extension attaches to system_admin; other roles stay explicit."""
    new_permission: Permission = "system.future.permission"  # type: ignore[assignment]
    # ROLE_PERMISSIONS is intentionally the module default (no role-list edit).
    policy = CatalogAuthorizationPolicy(
        role_permissions=ROLE_PERMISSIONS,
        catalog=PERMISSION_CATALOG + (new_permission,),
    )
    scope = AuthScope.system()
    assert (
        policy.allows(
            RoleAssignments(system_roles=("system_admin",)),
            new_permission,
            scope,
        )
        is True
    )
    for role in ("workspace_admin", "member", "viewer"):
        assignments = RoleAssignments(
            workspace_roles={"ws_a": role},  # type: ignore[dict-item]
            workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
        )
        assert policy.allows(assignments, new_permission, scope) is False


def _applicable_scope(permission: str) -> AuthScope:
    if permission.startswith("system."):
        return AuthScope.system()
    if permission.startswith("workspace."):
        return AuthScope.workspace("ws_a")
    return AuthScope.project("ws_a", "prj_1")


@pytest.mark.parametrize("permission", list(PERMISSION_CATALOG))
def test_system_admin_allows_every_registered_catalog_permission(
    permission: str,
) -> None:
    """#509 Finding 8: parametrize allows for every catalog key at AuthScope."""
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(system_roles=("system_admin",))
    assert (
        policy.allows(assignments, permission, _applicable_scope(permission)) is True
    )


@pytest.mark.parametrize("permission", list(PERMISSION_CATALOG))
@pytest.mark.parametrize(
    ("role", "scheme_permissions"),
    (
        ("member", DEFAULT_SCHEME_MEMBER_PERMISSIONS),
        ("viewer", DEFAULT_SCHEME_VIEWER_PERMISSIONS),
    ),
)
def test_member_and_viewer_do_not_automatically_receive_catalog_permissions(
    permission: str,
    role: str,
    scheme_permissions: tuple[str, ...],
) -> None:
    """#509: catalog growth does not auto-grant member/viewer; schemes stay explicit."""
    policy = CatalogAuthorizationPolicy()
    assignments = RoleAssignments(
        workspace_roles={"ws_a": role},  # type: ignore[dict-item]
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )
    allowed = policy.allows(assignments, permission, _applicable_scope(permission))
    assert allowed is (permission in scheme_permissions)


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
            workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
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
    assignments = RoleAssignments(
        workspace_roles={"ws_a": "member"},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )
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
    assignments = RoleAssignments(
        workspace_roles={"ws_other": "workspace_admin"},
        workspace_schemes={"ws_other": DEFAULT_PERMISSION_SCHEME},
    )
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
    assignments = RoleAssignments(
        workspace_roles={"ws_a": "viewer"},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )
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
