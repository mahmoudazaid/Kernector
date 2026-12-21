"""Project RBAC authorizer for contract-change compare and read (#738)."""

from __future__ import annotations

from collections.abc import Callable

from composition.auth.project_permission import may_access_project
from domain.auth.authorization import AuthorizationPolicy, RoleAssignments
from domain.project.access import ProjectAccessCaller, ProjectAccessPolicy

_ACTION_PERMISSION = {
    "read": "project.read",
    "write": "project.write",
    "compare": "project.write",
}

AssignmentsFor = Callable[[ProjectAccessCaller], RoleAssignments]


class ProjectPermissionAuthorizer:
    """Deny unless the trusted caller may access the project with RBAC."""

    def __init__(
        self,
        *,
        workspace_id: str,
        access_policy: ProjectAccessPolicy,
        authz_policy: AuthorizationPolicy,
        assignments_for: AssignmentsFor,
    ) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("workspace_id must be a non-empty string")
        self._workspace_id = workspace_id.strip()
        self._access_policy = access_policy
        self._authz_policy = authz_policy
        self._assignments_for = assignments_for

    def permit(
        self,
        *,
        workspace_id: str,
        project_id: str,
        action: str,
        caller: object,
    ) -> bool:
        if workspace_id != self._workspace_id:
            return False
        if not isinstance(caller, ProjectAccessCaller):
            return False
        if caller.workspace_id != self._workspace_id:
            return False
        permission = _ACTION_PERMISSION.get(action)
        if permission is None:
            return False
        assignments = self._assignments_for(caller)
        return may_access_project(
            access_policy=self._access_policy,
            authz_policy=self._authz_policy,
            assignments=assignments,
            caller=caller,
            project_id=project_id,
            permission=permission,
        )
