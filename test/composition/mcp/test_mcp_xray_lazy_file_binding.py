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
