"""Trusted-workspace authorization for contract change use cases."""

from __future__ import annotations

from domain.project.access import ProjectAccessCaller


class TrustedWorkspaceAuthorizer:
    """Allow actions only for the workspace bound at construction.

    Production wiring uses the project RBAC authorizer. This class remains a
    test double that still requires a trusted caller in the same workspace.
    """

    def __init__(self, workspace_id: str) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("workspace_id must be a non-empty string")
        self._workspace_id = workspace_id.strip()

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
        if not isinstance(project_id, str) or not project_id.strip():
            return False
        if not isinstance(action, str) or not action.strip():
            return False
        return True
