"""Canonical permission catalog and role → permission matrix (#456).

``system_admin`` lists the nine catalog grants explicitly — it is not a
wildcard. Newly added catalog keys do not attach to any role until listed.
"""

from __future__ import annotations

from typing import Literal

Permission = Literal[
    "system.users.manage",
    "system.workspaces.manage",
    "system.settings.manage",
    "system.audit.read",
    "workspace.memberships.manage",
    "workspace.projects.manage",
    "workspace.ai_settings.manage",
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
    "system.settings.manage",
    "system.audit.read",
    "workspace.memberships.manage",
    "workspace.projects.manage",
    "workspace.ai_settings.manage",
    "project.read",
    "project.write",
)

SYSTEM_ADMIN_PERMISSIONS: tuple[Permission, ...] = (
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

ROLE_PERMISSIONS: dict[Role, tuple[Permission, ...]] = {
    "system_admin": SYSTEM_ADMIN_PERMISSIONS,
    "workspace_admin": (
        "workspace.memberships.manage",
        "workspace.projects.manage",
        "workspace.ai_settings.manage",
        "project.read",
        "project.write",
    ),
    "member": ("project.read", "project.write"),
    "viewer": ("project.read",),
}
