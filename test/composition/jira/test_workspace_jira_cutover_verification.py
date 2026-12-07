"""#572 seam 2: cross-consumer offline verification matrix (routing, isolation, auth).

Supporting evidence cites existing consumer tests; this module adds the
cross-cutting cells and the HTTP ``workspace.connectors.manage`` denial gap.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from application.errors import JiraEditionNotSelectedError
from composition import container as composition_container
from composition.jira.edition import (
    hub_jira_adapter_kind,
    require_workspace_jira_edition,
    resolve_workspace_jira_edition,
)
from composition.project.connectors import configured_connectors
from composition.test_design.jira_cloud_source import JiraCloudTestDesignSource
from composition.test_design.jira_data_center_source import (
    JiraDataCenterTestDesignSource,
)
from composition.xray_export.wiring import build_xray_importer
from domain.auth.authorization import RoleAssignments
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from infrastructure.config import DomainToolSettings, XraySettings, load_settings
from infrastructure.connectors.xray.cloud import XrayCloudImporter
from infrastructure.connectors.xray.server import XrayServerImporter
from presentation.http import deps
from presentation.http.app import create_app
from test.composition.jira.jira_fakes import (
    ACME,
    DEFAULT_WORKSPACE_ID,
    connection,
    dc_settings,
    jira_settings,
    seed_workspace_edition,
    stores,
)

REPO_ROOT = Path(__file__).resolve().parents[3]

# Consumer → cell → supporting evidence (existing offline tests) or covered here.
MATRIX_EVIDENCE: dict[str, dict[str, str]] = {
    "hub": {
        "routing_ignores_env": (
            "test/composition/jira/test_jira_edition.py"
            "::test_hub_routing_ignores_process_env_data_center_flag"
        ),
        "missing_edition": (
            "test/composition/jira/test_jira_edition.py"
            "::test_require_fails_closed_when_edition_unset"
        ),
        "cloud_dc_same_process": "test_workspace_jira_cutover_verification.py::test_cloud_and_dc_workspaces_resolve_in_same_process",
        "http_manage_denial": "test_workspace_jira_cutover_verification.py::test_http_jira_configuration_put_denied_without_connectors_manage",
        "http_missing_trusted": (
            "test/presentation/http/test_cross_workspace_leakage.py"
            "::test_jira_dc_pat_submit_denied_without_trusted_membership"
        ),
    },
    "test_design": {
        "routing_cloud": (
            "test/composition/test_design/test_test_design_workspace_jira_sources.py"
            "::test_registers_cloud_jira_from_workspace_edition_without_env_dc"
        ),
        "routing_dc": (
            "test/composition/test_design/test_test_design_workspace_jira_sources.py"
            "::test_registers_data_center_jira_from_workspace_edition_without_env_dc"
        ),
        "missing_edition": (
            "test/composition/test_design/test_test_design_workspace_jira_sources.py"
            "::test_omits_jira_when_workspace_edition_unset"
        ),
        "http_coexistence": (
            "test/presentation/http/test_test_design_jira_coexistence.py"
            "::test_cloud_and_data_center_coexist_via_http_entry_points"
        ),
    },
    "mcp": {
        "caller_workspace": (
            "test/composition/jira/test_bc_non_reroute.py"
            "::test_mcp_test_design_binding_uses_caller_workspace"
        ),
        "missing_caller": (
            "test/composition/jira/test_bc_non_reroute.py"
            "::test_mcp_test_design_binding_fails_closed_without_caller"
        ),
        "xray_isolation": (
            "test/composition/mcp/test_mcp_xray_workspace_isolation.py"
            "::test_same_binding_resolves_importer_per_caller_workspace"
        ),
        "unauthorized": (
            "test/composition/mcp/test_mcp_xray_exposure.py"
            "::test_unauthorized_caller_is_unavailable_and_never_reaches_xray"
        ),
    },
    "xray": {
        "routing_no_env_token": (
            "test/composition/xray_export/test_workspace_xray_importer.py"
            "::test_data_center_edition_builds_server_importer_from_hub_vault"
        ),
        "missing_edition": (
            "test/composition/xray_export/test_workspace_xray_importer.py"
            "::test_missing_edition_raises_typed_error"
        ),
        "conflicting_env_here": "test_workspace_jira_cutover_verification.py::test_xray_importer_ignores_conflicting_legacy_env_token",
    },
    "connectors": {
        "hub_vault": (
            "test/composition/project/test_configured_connectors.py"
            "::test_data_center_edition_uses_hub_credential_not_cloud_grant"
        ),
        "env_diverges": (
            "test/composition/project/test_configured_connectors.py"
            "::test_hub_connector_uses_workspace_url_even_when_env_diverges"
        ),
        "conflicting_env_here": "test_workspace_jira_cutover_verification.py::test_configured_connectors_follow_workspace_edition_with_legacy_env_present",
    },
}


def _test_fn_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    }


def test_matrix_supporting_evidence_tests_exist() -> None:
    """Every cited supporting evidence node is present in the repo."""
    missing: list[str] = []
    for consumer, cells in MATRIX_EVIDENCE.items():
        for cell, ref in cells.items():
            file_part, _, test_name = ref.partition("::")
            if file_part.endswith("test_workspace_jira_cutover_verification.py"):
                path = Path(__file__)
            else:
                path = REPO_ROOT / file_part
            if not path.is_file():
                missing.append(f"{consumer}.{cell}: missing file {file_part}")
                continue
            if test_name not in _test_fn_names(path):
                missing.append(f"{consumer}.{cell}: missing {ref}")
    assert missing == []


def _xray_cloud(**overrides: object) -> XraySettings:
    values: dict[str, object] = {
        "deployment": "cloud",
        "project_key": "QA",
        "link_type": "Test",
        "client_id": "xray-client-id",
        "client_secret": "xray-client-secret",
        "jira_cloud_id": ACME.cloud_id,
    }
    values.update(overrides)
    return XraySettings(**values)  # type: ignore[arg-type]


def test_cloud_and_dc_workspaces_resolve_in_same_process(tmp_path: Path) -> None:
    """Cloud + Data Center workspaces coexist; conflicting process env must not win."""
    settings = replace(
        jira_settings(load_settings(), tmp_path, seed_oauth=True),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
        xray=_xray_cloud(),
        jira_data_center=None,
    )
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_cloud")
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id="ws_dc",
        base_url="https://jira-dc.example.com",
        url_provenance="hub_admin",
    )

    assert resolve_workspace_jira_edition(settings, workspace_id="ws_cloud") == "cloud"
    assert (
        resolve_workspace_jira_edition(settings, workspace_id="ws_dc") == "data_center"
    )
    assert hub_jira_adapter_kind(settings, workspace_id="ws_cloud") == "cloud"
    assert hub_jira_adapter_kind(settings, workspace_id="ws_dc") == "data_center"

    cloud_sources = composition_container.build_test_design_sources(
        settings, workspace_id="ws_cloud"
    )
    dc_sources = composition_container.build_test_design_sources(
        settings, workspace_id="ws_dc"
    )
    assert isinstance(cloud_sources.resolve("jira"), JiraCloudTestDesignSource)
    assert isinstance(dc_sources.resolve("jira"), JiraDataCenterTestDesignSource)


def test_xray_importer_ignores_conflicting_legacy_env_token(tmp_path: Path) -> None:
    settings = dc_settings(load_settings(), tmp_path, token="hub-pat-token")
    settings = replace(
        settings,
        xray=_xray_cloud(),
        jira_data_center=replace(
            settings.jira_data_center, token="env-must-not-be-used"
        ),
    )

    importer = build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID)

    assert isinstance(importer, XrayServerImporter)
    assert "hub-pat-token" in importer._client.headers["Authorization"]
    assert "env-must-not-be-used" not in importer._client.headers["Authorization"]


def test_configured_connectors_follow_workspace_edition_with_legacy_env_present(
    tmp_path: Path,
) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray_cloud())
    _, grants = stores(settings)
    grants.save(connection(site=ACME, project_keys=("ENG",)))
    seed_workspace_edition(settings, edition="cloud", workspace_id=DEFAULT_WORKSPACE_ID)

    connectors = configured_connectors(settings, workspace_id=DEFAULT_WORKSPACE_ID)
    assert "jira" in connectors.values()


def test_require_missing_edition_is_shared_fail_closed_contract(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
        ),
    )
    with pytest.raises(JiraEditionNotSelectedError):
        require_workspace_jira_edition(settings, workspace_id="ws_unset")
    with pytest.raises(JiraEditionNotSelectedError):
        build_xray_importer(
            replace(settings, xray=_xray_cloud()), workspace_id="ws_unset"
        )


def test_http_jira_configuration_put_denied_without_connectors_manage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HTTP boundary: member without workspace.connectors.manage gets 403."""
    from infrastructure.config import CredentialVaultSettings
    from test.composition.jira.jira_fakes import seed_workspace_edition as seed

    workspace_id = "ws_http_auth"
    settings = replace(
        load_settings(),
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id=workspace_id,
        ),
        jira_data_center=None,
    )
    seed(settings, edition="cloud", workspace_id=workspace_id)

    def _member_assignments(_settings, caller: ProjectAccessCaller) -> RoleAssignments:
        return RoleAssignments(
            workspace_roles={caller.workspace_id: "member"},
            workspace_schemes={caller.workspace_id: DEFAULT_PERMISSION_SCHEME},
        )

    monkeypatch.setattr(deps, "_role_assignments_for", _member_assignments)
    app = create_app()
    app.dependency_overrides[deps.get_settings] = lambda: settings
    app.dependency_overrides[deps.get_trusted_caller] = lambda: ProjectAccessCaller(
        principal=Principal(user_id="usr_member", username="member"),
        workspace_id=workspace_id,
    )
    client = TestClient(app, follow_redirects=False)

    response = client.put(
        "/api/v1/connectors/jira/configuration",
        json={
            "edition": "cloud",
            "base_url": None,
            "expected_version": 0,
        },
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "Forbidden."
