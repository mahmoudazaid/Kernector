"""In-process revision use-case wiring uses a caller-supplied SQLite path."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.contract_change.revisions import IngestContractRevisionRequest
from composition.contract_change.wiring import build_contract_revision_use_cases
from composition.project.container import build_project_store
from domain.auth.authorization import AuthScope, RoleAssignments
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from domain.project.models import Project
from infrastructure.config import load_settings
from infrastructure.contract_change.errors import ContractChangeStoreError

WS = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CALLER = ProjectAccessCaller(
    principal=Principal(user_id="usr_alice", username="alice"),
    workspace_id=WS,
)
RAW = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'


class _Access:
    def can_read(self, caller: ProjectAccessCaller, project_id: str) -> bool:
        return True

    def readable_projects(self, caller: ProjectAccessCaller) -> tuple[str, ...]:
        return ("proj",)


class _Authz:
    def allows(
        self, assignments: RoleAssignments, permission: str, scope: AuthScope
    ) -> bool:
        return permission in {"project.read", "project.write"}


def _seed_project() -> None:
    with build_project_store(load_settings(), workspace_id=WS).transaction() as tx:
        tx.projects.add(
            Project("proj", "API", "api", 1)
        )


def test_revision_wiring_rejects_legacy_workspace_slug(tmp_path: Path) -> None:
    with pytest.raises(ContractChangeStoreError, match="workspace_uuid"):
        build_contract_revision_use_cases(
            tmp_path / "cc.sqlite",
            "ws-a",
            settings=load_settings(),
            access_policy=_Access(),
            authz_policy=_Authz(),
            assignments_for=lambda _caller: RoleAssignments(),
        )


def test_revision_wiring_ingests_on_caller_supplied_path(tmp_path: Path) -> None:
    _seed_project()
    path = tmp_path / "cc.sqlite"
    use_cases = build_contract_revision_use_cases(
        path,
        WS,
        settings=load_settings(),
        access_policy=_Access(),
        authz_policy=_Authz(),
        assignments_for=lambda _caller: RoleAssignments(),
    )
    result = use_cases.ingest.execute(
        IngestContractRevisionRequest(
            project_id="proj",
            contract_id="api",
            original_bytes=RAW,
            source_type="upload",
            source_id="spec.json",
            caller=CALLER,
            media_hint="json",
            declared_format="openapi_3_0",
            locator="spec.json",
        )
    )
    assert result.created is True
    assert path.exists()
