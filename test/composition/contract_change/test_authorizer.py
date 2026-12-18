"""Project RBAC authorizer for contract-change compare and read."""

from __future__ import annotations

from pathlib import Path

from composition.contract_change.authorizer import ProjectPermissionAuthorizer
from composition.contract_change.wiring import build_contract_change_services
from domain.auth.authorization import AuthScope, RoleAssignments
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from infrastructure.contract_change.errors import ContractChangeStoreError

WS = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CALLER = ProjectAccessCaller(
    principal=Principal(user_id="usr_alice", username="alice"),
    workspace_id=WS,
)


class _Access:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed

    def can_read(self, caller: ProjectAccessCaller, project_id: str) -> bool:
        return self.allowed and project_id == "proj"

    def readable_projects(self, caller: ProjectAccessCaller) -> tuple[str, ...]:
        return ("proj",) if self.allowed else ()


class _Authz:
    def __init__(self, permissions: frozenset[str]) -> None:
        self.permissions = permissions

    def allows(
        self, assignments: RoleAssignments, permission: str, scope: AuthScope
    ) -> bool:
        return permission in self.permissions


def _authorizer(*, can_read: bool, permissions: frozenset[str]) -> ProjectPermissionAuthorizer:
    return ProjectPermissionAuthorizer(
        workspace_id=WS,
        access_policy=_Access(can_read),
        authz_policy=_Authz(permissions),
        assignments=RoleAssignments(),
    )


def test_compare_requires_project_write_after_can_read() -> None:
    allowed = _authorizer(can_read=True, permissions=frozenset({"project.write"}))
    denied_read = _authorizer(can_read=False, permissions=frozenset({"project.write"}))
    denied_perm = _authorizer(can_read=True, permissions=frozenset({"project.read"}))
    assert allowed.permit(
        workspace_id=WS, project_id="proj", action="compare", caller=CALLER
    )
    assert not denied_read.permit(
        workspace_id=WS, project_id="proj", action="compare", caller=CALLER
    )
    assert not denied_perm.permit(
        workspace_id=WS, project_id="proj", action="compare", caller=CALLER
    )


def test_read_requires_project_read_after_can_read() -> None:
    allowed = _authorizer(can_read=True, permissions=frozenset({"project.read"}))
    denied = _authorizer(can_read=True, permissions=frozenset())
    assert allowed.permit(
        workspace_id=WS, project_id="proj", action="read", caller=CALLER
    )
    assert not denied.permit(
        workspace_id=WS, project_id="proj", action="read", caller=CALLER
    )


def test_authorizer_rejects_untrusted_caller_object() -> None:
    authorizer = _authorizer(
        can_read=True, permissions=frozenset({"project.read", "project.write"})
    )
    assert not authorizer.permit(
        workspace_id=WS, project_id="proj", action="read", caller=object()
    )


def test_wiring_rejects_legacy_workspace_slug(tmp_path: Path) -> None:
    try:
        build_contract_change_services(
            tmp_path / "cc.sqlite",
            "ws-a",
            access_policy=_Access(True),
            authz_policy=_Authz(frozenset({"project.read", "project.write"})),
            assignments=RoleAssignments(),
        )
    except ContractChangeStoreError as error:
        assert "workspace_uuid" in str(error)
    else:
        raise AssertionError("legacy workspace slug must be refused")
