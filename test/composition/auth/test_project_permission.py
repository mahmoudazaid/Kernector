"""Dual-check project isolation + RBAC (#456)."""

from __future__ import annotations

from composition.auth.project_permission import (
    may_access_project,
    may_manage_ai_settings,
    may_manage_workspace_projects,
)
from domain.auth.authorization import CatalogAuthorizationPolicy, RoleAssignments
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller


class _AllowAllAccess:
    def can_read(self, caller: ProjectAccessCaller, project_id: str) -> bool:
        return True

    def readable_projects(self, caller: ProjectAccessCaller) -> tuple[str, ...]:
        return ("prj_1", "prj_2")


class _DenyAccess:
    def can_read(self, caller: ProjectAccessCaller, project_id: str) -> bool:
        return False

    def readable_projects(self, caller: ProjectAccessCaller) -> tuple[str, ...]:
        return ()


def _caller() -> ProjectAccessCaller:
    return ProjectAccessCaller(
        principal=Principal(user_id="usr_a", username="alice"),
        workspace_id="ws_a",
    )


def test_viewer_may_read_but_not_write_when_access_granted() -> None:
    assignments = RoleAssignments(workspace_roles={"ws_a": "viewer"})
    policy = CatalogAuthorizationPolicy()
    caller = _caller()
    assert (
        may_access_project(
            access_policy=_AllowAllAccess(),
            authz_policy=policy,
            assignments=assignments,
            caller=caller,
            project_id="prj_1",
            permission="project.read",
        )
        is True
    )
    assert (
        may_access_project(
            access_policy=_AllowAllAccess(),
            authz_policy=policy,
            assignments=assignments,
            caller=caller,
            project_id="prj_1",
            permission="project.write",
        )
        is False
    )


def test_grant_without_permission_still_denied() -> None:
    assignments = RoleAssignments(workspace_roles={"ws_a": "viewer"})
    assert (
        may_access_project(
            access_policy=_AllowAllAccess(),
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=assignments,
            caller=_caller(),
            project_id="prj_1",
            permission="project.write",
        )
        is False
    )


def test_permission_without_project_access_denied() -> None:
    assignments = RoleAssignments(workspace_roles={"ws_a": "member"})
    assert (
        may_access_project(
            access_policy=_DenyAccess(),
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=assignments,
            caller=_caller(),
            project_id="prj_1",
            permission="project.read",
        )
        is False
    )


def test_member_cannot_manage_workspace_projects() -> None:
    assert (
        may_manage_workspace_projects(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(workspace_roles={"ws_a": "member"}),
            workspace_id="ws_a",
        )
        is False
    )


def test_workspace_admin_may_manage_workspace_projects() -> None:
    assert (
        may_manage_workspace_projects(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(workspace_roles={"ws_a": "workspace_admin"}),
            workspace_id="ws_a",
        )
        is True
    )


def test_member_cannot_manage_ai_settings() -> None:
    assert (
        may_manage_ai_settings(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(workspace_roles={"ws_a": "member"}),
            workspace_id="ws_a",
        )
        is False
    )


def test_viewer_cannot_manage_ai_settings() -> None:
    assert (
        may_manage_ai_settings(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(workspace_roles={"ws_a": "viewer"}),
            workspace_id="ws_a",
        )
        is False
    )


def test_workspace_admin_may_manage_ai_settings() -> None:
    assert (
        may_manage_ai_settings(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(workspace_roles={"ws_a": "workspace_admin"}),
            workspace_id="ws_a",
        )
        is True
    )


def test_system_admin_may_manage_ai_settings_for_trusted_workspace() -> None:
    assert (
        may_manage_ai_settings(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(system_roles=("system_admin",)),
            workspace_id="ws_a",
        )
        is True
    )


def test_workspace_admin_ai_settings_denied_for_other_workspace_scope() -> None:
    assert (
        may_manage_ai_settings(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(workspace_roles={"ws_a": "workspace_admin"}),
            workspace_id="ws_b",
        )
        is False
    )
