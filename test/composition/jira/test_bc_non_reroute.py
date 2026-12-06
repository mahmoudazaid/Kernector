"""Story C surfaces must route through Hub edition (#569); headless stays env-bound."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
COMPOSITION = ROOT / "composition"


def _imports_hub_edition(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "composition.jira.edition" or node.module.endswith(
                ".jira.edition"
            ):
                return True
            if node.module == "composition.jira" and any(
                alias.name
                in {"edition", "resolve_workspace_jira_edition", "hub_jira_adapter_kind"}
                for alias in node.names
            ):
                return True
        if isinstance(node, ast.Import):
            for alias in node.names:
                if "jira.edition" in alias.name:
                    return True
    return False


def test_test_design_may_import_hub_edition_resolver() -> None:
    assert _imports_hub_edition(COMPOSITION / "test_design" / "facade.py")
    assert _imports_hub_edition(COMPOSITION / "container.py")


def test_mcp_xray_and_connectors_import_hub_edition_resolver() -> None:
    assert _imports_hub_edition(COMPOSITION / "xray_export" / "wiring.py")
    assert _imports_hub_edition(COMPOSITION / "xray_export" / "destination.py")
    assert _imports_hub_edition(COMPOSITION / "project" / "connectors.py")
    assert "current_caller" in (
        COMPOSITION / "mcp" / "test_design.py"
    ).read_text(encoding="utf-8")
    assert "current_caller" in (
        COMPOSITION / "xray_export" / "mcp.py"
    ).read_text(encoding="utf-8")


def test_project_configured_connectors_use_hub_edition_and_vault() -> None:
    path = COMPOSITION / "project" / "connectors.py"
    source = path.read_text(encoding="utf-8")
    assert "resolve_workspace_jira_edition" in source
    assert "bound_hub_credential_store" in source
    assert "bound_env_hub_credential_store" not in source
    assert "JiraDataCenterStateStore" not in source


def test_headless_env_composition_remains_without_hub_edition_import() -> None:
    """Explicit headless/local path stays on env/JSON (3A remap)."""
    path = COMPOSITION / "jira" / "data_center.py"
    assert path.exists()
    assert not _imports_hub_edition(path)


def test_load_settings_xor_constraint_remains_for_process_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from infrastructure.config import load_settings

    for name in (
        "JIRA_DC_BASE_URL",
        "JIRA_DC_TOKEN",
        "JIRA_DC_OAUTH_CLIENT_ID",
        "JIRA_DC_OAUTH_CLIENT_SECRET",
        "JIRA_DC_OAUTH_REDIRECT_URI",
        "JIRA_OAUTH_CLIENT_ID",
        "JIRA_OAUTH_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("JIRA_DC_TOKEN", "dc-token-value")
    monkeypatch.setenv("JIRA_OAUTH_CLIENT_ID", "cloud-client")

    with pytest.raises(ValueError, match="mutually exclusive"):
        load_settings()


def test_mcp_test_design_binding_uses_caller_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from composition.mcp import test_design as mcp_td
    from composition.mcp.access import McpCallerContext, bind_caller
    from infrastructure.config import DomainToolSettings, load_settings
    from test.composition.jira.jira_fakes import seed_workspace_edition

    settings = load_settings()
    settings = replace(
        settings,
        document_catalog=replace(
            settings.document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id="ws_catalog",
        ),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
        jira_data_center=None,
    )
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_caller")

    seen: list[str] = []

    def _capture(settings_arg, *, workspace_id: str, **_kwargs):
        seen.append(workspace_id)

        class _Reg:
            providers = ("github",)

        return _Reg()

    monkeypatch.setattr("composition.container.build_test_design_sources", _capture)
    binding = mcp_td.build_mcp_test_design_binding(settings)
    caller = McpCallerContext(
        workspace_id="ws_caller",
        profile_id="p1",
        project_id="proj",
        allowlist=frozenset(),
    )
    with bind_caller(caller):
        assert binding.start_providers == ("github",)
    assert seen == ["ws_caller"]


def test_mcp_test_design_binding_fails_closed_without_caller(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    from composition.mcp import test_design as mcp_td
    from composition.mcp.access import MissingCallerContextError
    from infrastructure.config import DomainToolSettings, load_settings

    settings = replace(
        load_settings(),
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id="ws_catalog",
        ),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
        jira_data_center=None,
    )
    binding = mcp_td.build_mcp_test_design_binding(settings)
    with pytest.raises(MissingCallerContextError):
        _ = binding.start_providers
