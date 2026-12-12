"""Canonical permission catalog and role → permission matrix (#456, #563, #509).

``system_admin`` grants are catalog-derived: ``ROLE_PERMISSIONS["system_admin"]``
(and ``SYSTEM_ADMIN_PERMISSIONS``) **is** ``PERMISSION_CATALOG``. Newly
registered catalog keys attach to active System Admin without a separate
role-list edit. Unregistered keys remain default-deny.

Workspace membership roles (``workspace_admin`` / ``member`` / ``viewer``)
resolve through ``DEFAULT_PERMISSION_SCHEME`` bindings (#563), not
``ROLE_PERMISSIONS``. The fixed matrix retains ``system_admin`` only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Permission = Literal[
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
]

Role = Literal[
    "system_admin",
    "workspace_admin",
    "member",
    "viewer",
]

WorkspaceRole = Literal["workspace_admin", "member", "viewer"]

PERMISSION_CATALOG: tuple[Permission, ...] = (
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

# #509: alias the catalog — do not maintain a divergent explicit grant list.
SYSTEM_ADMIN_PERMISSIONS: tuple[Permission, ...] = PERMISSION_CATALOG

# Fixed system matrix only (#563). Workspace roles come from schemes.
ROLE_PERMISSIONS: dict[Role, tuple[Permission, ...]] = {
    "system_admin": PERMISSION_CATALOG,
}

# Seeded default-scheme binding literals (former ROLE_PERMISSIONS workspace rows).
DEFAULT_SCHEME_WORKSPACE_ADMIN_PERMISSIONS: tuple[Permission, ...] = (
    "workspace.memberships.manage",
    "workspace.projects.manage",
    "workspace.ai_settings.manage",
    "workspace.connectors.manage",
    "project.read",
    "project.write",
)
DEFAULT_SCHEME_MEMBER_PERMISSIONS: tuple[Permission, ...] = (
    "project.read",
    "project.write",
)
DEFAULT_SCHEME_VIEWER_PERMISSIONS: tuple[Permission, ...] = ("project.read",)

DEFAULT_PERMISSION_SCHEME_ID = "scheme_default_v1"


@dataclass(frozen=True, slots=True)
class SchemeBinding:
    """One membership-role → permission set inside a permission scheme (#563)."""

    role_key: WorkspaceRole
    permissions: tuple[Permission, ...]


@dataclass(frozen=True, slots=True)
class PermissionScheme:
    """Named permission scheme with membership-role bindings (#563)."""

    scheme_id: str
    name: str
    bindings: tuple[SchemeBinding, ...]

    def permissions_for(self, role_key: WorkspaceRole) -> tuple[Permission, ...]:
        for binding in self.bindings:
            if binding.role_key == role_key:
                return binding.permissions
        return ()


DEFAULT_PERMISSION_SCHEME = PermissionScheme(
    scheme_id=DEFAULT_PERMISSION_SCHEME_ID,
    name="Default workspace scheme",
    bindings=(
        SchemeBinding(
            role_key="workspace_admin",
            permissions=DEFAULT_SCHEME_WORKSPACE_ADMIN_PERMISSIONS,
        ),
        SchemeBinding(
            role_key="member",
            permissions=DEFAULT_SCHEME_MEMBER_PERMISSIONS,
        ),
        SchemeBinding(
            role_key="viewer",
            permissions=DEFAULT_SCHEME_VIEWER_PERMISSIONS,
        ),
    ),
)
