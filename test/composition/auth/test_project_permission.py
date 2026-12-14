"""Dual-check project isolation + RBAC (#456)."""

from __future__ import annotations

from composition.auth.project_permission import (
    may_access_project,
    may_manage_workspace_projects,
)
from domain.auth.authorization import CatalogAuthorizationPolicy, RoleAssignments
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller


def _ws_role(role: str) -> RoleAssignments:
    return RoleAssignments(
        workspace_roles={"ws_a": role},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )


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
    assignments = _ws_role("viewer")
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
    assignments = _ws_role("viewer")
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
    assignments = _ws_role("member")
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
            assignments=_ws_role("member"),
            workspace_id="ws_a",
        )
        is False
    )


def test_workspace_admin_may_manage_workspace_projects() -> None:
    assert (
        may_manage_workspace_projects(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=_ws_role("workspace_admin"),
            workspace_id="ws_a",
        )
        is True
    )


def test_system_admin_assignments_may_read_and_write_when_isolation_allows() -> None:
    """#509: dual-check still needs project.* even when isolation bypasses grants."""
    assignments = RoleAssignments(system_roles=("system_admin",))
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
        is True
    )
    assert (
        may_manage_workspace_projects(
            authz_policy=policy,
            assignments=assignments,
            workspace_id="ws_a",
        )
        is True
    )


def test_system_admin_still_denied_when_isolation_denies() -> None:
    assignments = RoleAssignments(system_roles=("system_admin",))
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
