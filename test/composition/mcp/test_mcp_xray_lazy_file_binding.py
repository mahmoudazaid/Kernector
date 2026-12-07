"""Lazy MCP file binding forwards real Xray port methods (#569 review)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from composition.mcp.access import McpCallerContext, bind_caller
from composition.xray_export.caller_binding import build_caller_xray_file_create_binding
from infrastructure.config import DomainToolSettings, XraySettings, load_settings
from test.composition.jira.jira_fakes import (
    ACME,
    connection,
    jira_settings,
    seed_workspace_edition,
    stores,
)


def _settings(tmp_path: Path):
    return replace(
        jira_settings(load_settings(), tmp_path),
        xray=XraySettings(
            deployment="cloud",
            project_key="QA",
            link_type="Test",
            client_id="xray-client-id",
            client_secret="xray-client-secret",
            jira_cloud_id=ACME.cloud_id,
        ),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
    )


def test_lazy_binding_forwards_lookup_and_updater_ports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_a")
    _, grants = stores(settings, workspace_id="ws_a")
    grants.save(connection(site=ACME, project_keys=("QA",)))

    mock = MagicMock(name="importer")
    mock.find_issues.return_value = "found"
    mock.list_tests.return_value = ("T-1",)
    mock.capabilities.return_value = "caps"
    mock.test_details.return_value = "details"
    mock.update_test.return_value = None

    monkeypatch.setattr(
        "composition.xray_export.wiring.build_xray_importer",
        lambda *a, **k: mock,
    )
    monkeypatch.setattr(
        "composition.xray_export.destination.authorize_xray_destination",
        lambda *a, **k: MagicMock(
            site_id=ACME.cloud_id, site_url=ACME.site_url, project_key="QA"
        ),
    )

    binding = build_caller_xray_file_create_binding(settings)
    assert binding is not None
    caller = McpCallerContext(
        workspace_id="ws_a",
        profile_id="p",
        project_id="proj",
        allowlist=frozenset(),
    )
    with bind_caller(caller):
        assert binding.lookup.find_issues(("QA-1",)) == "found"
        assert binding.lookup.list_tests("QA") == ("T-1",)
        assert binding.updater.capabilities() == "caps"
        assert binding.updater.test_details(("QA-1",)) == "details"
        binding.updater.update_test(MagicMock())
        assert "acme.atlassian.net" in binding.destination_label


def test_cached_file_tools_resolve_destination_label_per_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """File tools must not freeze the first caller's host into the process cache."""
    from composition.mcp.tool_registry import McpToolContribution
    from domain.test_management.xray import XrayTestCreateSchema
    from packs.software_delivery.registration import build_mcp_tools
    from packs.software_delivery.tools.create_xray_tests_from_files import TOOL_NAME
    from packs.software_delivery.tools.xray_target import TOOL_NAME as TARGET_TOOL
    from test.composition.jira.jira_fakes import BETA

    settings = _settings(tmp_path)
    for workspace_id, site in (("ws_a", ACME), ("ws_b", BETA)):
        seed_workspace_edition(settings, edition="cloud", workspace_id=workspace_id)
        _, grants = stores(settings, workspace_id=workspace_id)
        grants.save(connection(site=site, project_keys=("QA",)))

    def _authorize(_settings, *, workspace_id: str, **_kwargs):
        site = ACME if workspace_id == "ws_a" else BETA
        return MagicMock(
            site_id=site.cloud_id, site_url=site.site_url, project_key="QA"
        )

    importer = MagicMock()
    importer.schema.return_value = XrayTestCreateSchema("QA", True, True, True, True)
    monkeypatch.setattr(
        "composition.xray_export.destination.authorize_xray_destination",
        _authorize,
    )
    monkeypatch.setattr(
        "composition.xray_export.wiring.build_xray_importer",
        lambda *a, **k: importer,
    )

    binding = build_caller_xray_file_create_binding(settings)
    assert binding is not None
    contributions = {
        tool_id: McpToolContribution(tool_id, "software-delivery", factory)
        for tool_id, factory in build_mcp_tools(xray_file_binding=binding)
    }
    target = contributions[TARGET_TOOL]
    create = contributions[TOOL_NAME]
    feature = "@Story:ABC-1\nFeature: F\n  Scenario: Login\n    Given x\n    Then y\n"
    hints_args = {"files": [{"path": "f/a.feature", "content": feature}]}

    def _caller(workspace_id: str) -> McpCallerContext:
        return McpCallerContext(
            workspace_id=workspace_id,
            profile_id="p",
            project_id="proj",
            allowlist=frozenset({TOOL_NAME, TARGET_TOOL}),
        )

    # First caller constructs and caches the tool instances (tools/list).
    with bind_caller(_caller("ws_a")):
        target.get()
        create.get()
        assert "acme.atlassian.net" in target.get().run({})
        label_a = create.get().approval_hints(hints_args).destination_label or ""
        assert "acme.atlassian.net" in label_a

    with bind_caller(_caller("ws_b")):
        payload = target.get().run({})
        assert "beta.atlassian.net" in payload
        assert "acme.atlassian.net" not in payload
        label_b = create.get().approval_hints(hints_args).destination_label or ""
        assert "beta.atlassian.net" in label_b
        assert "acme.atlassian.net" not in label_b
