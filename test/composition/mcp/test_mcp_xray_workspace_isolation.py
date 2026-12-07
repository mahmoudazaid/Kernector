"""Seam 3: same MCP Xray binding, two callers, no importer reuse (#569)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from composition.mcp.access import MissingCallerContextError, McpCallerContext, bind_caller
from composition.xray_export.mcp import build_mcp_xray_binding
from infrastructure.config import DomainToolSettings, XraySettings, load_settings
from test.composition.jira.jira_fakes import (
    ACME,
    connection,
    jira_settings,
    seed_workspace_edition,
    stores,
)


def _xray(**overrides: object) -> XraySettings:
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


def _caller(workspace_id: str) -> McpCallerContext:
    return McpCallerContext(
        workspace_id=workspace_id,
        profile_id="profile",
        project_id="project",
        allowlist=frozenset({"software_delivery.create_xray_tests"}),
    )


def test_same_binding_resolves_importer_per_caller_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = replace(
        jira_settings(load_settings(), tmp_path),
        xray=_xray(),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
    )
    for workspace_id in ("ws_a", "ws_b"):
        seed_workspace_edition(settings, edition="cloud", workspace_id=workspace_id)
        _, grants = stores(settings, workspace_id=workspace_id)
        grants.save(connection(site=ACME, project_keys=("QA",)))

    seen: list[str] = []
    importers: dict[str, MagicMock] = {}

    def _fake_importer(settings_arg, *, workspace_id: str, **_kwargs):
        seen.append(workspace_id)
        mock = MagicMock(name=f"importer-{workspace_id}")
        mock.schema.return_value = MagicMock()
        importers[workspace_id] = mock
        return mock

    monkeypatch.setattr(
        "composition.xray_export.wiring.build_xray_importer", _fake_importer
    )
    monkeypatch.setattr(
        "composition.xray_export.destination.authorize_xray_destination",
        lambda *a, **k: MagicMock(site_id="x", site_url="https://x", project_key="QA"),
    )

    binding = build_mcp_xray_binding(settings)
    assert binding is not None

    with bind_caller(_caller("ws_a")):
        first = binding.importer.schema()
    with bind_caller(_caller("ws_b")):
        second = binding.importer.schema()

    assert seen == ["ws_a", "ws_b"]
    assert importers["ws_a"] is not importers["ws_b"]
    assert first is importers["ws_a"].schema.return_value
    assert second is importers["ws_b"].schema.return_value


def test_missing_caller_fails_closed_on_destination(tmp_path: Path) -> None:
    settings = replace(
        jira_settings(load_settings(), tmp_path),
        xray=_xray(),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
    )
    _, grants = stores(settings)
    grants.save(connection(site=ACME, project_keys=("QA",)))
    binding = build_mcp_xray_binding(settings)
    assert binding is not None
    with pytest.raises(MissingCallerContextError):
        binding.importer.schema()
