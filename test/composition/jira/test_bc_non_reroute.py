"""Non–Test-Design B/C surfaces must not silently switch to Hub edition (#568/#569)."""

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
    """Story B cutover: Test Design facade + container may resolve Hub edition."""
    assert _imports_hub_edition(COMPOSITION / "test_design" / "facade.py")
    assert _imports_hub_edition(COMPOSITION / "container.py")
    for path in (
        COMPOSITION / "test_design" / "sources.py",
        COMPOSITION / "test_design" / "jira_cloud_source.py",
        COMPOSITION / "test_design" / "jira_data_center_source.py",
    ):
        if path.exists():
            assert not _imports_hub_edition(path), path


def test_mcp_and_xray_do_not_import_hub_edition_resolver() -> None:
    candidates = [
        *COMPOSITION.glob("mcp/**/*.py"),
        *COMPOSITION.glob("xray_export/**/*.py"),
    ]
    for path in candidates:
        assert not _imports_hub_edition(path), path


def test_project_configured_connectors_still_keys_off_process_env() -> None:
    path = COMPOSITION / "project" / "connectors.py"
    source = path.read_text(encoding="utf-8")
    assert "settings.jira_data_center" in source
    assert "bound_env_hub_credential_store" in source
    assert "bound_hub_credential_store" not in source.replace(
        "bound_env_hub_credential_store", ""
    )
    assert "resolve_workspace_jira_edition" not in source
    assert "hub_jira_adapter_kind" not in source
    assert not _imports_hub_edition(path)


def test_test_design_hub_project_keys_use_workspace_bound_store() -> None:
    path = COMPOSITION / "container.py"
    source = path.read_text(encoding="utf-8")
    assert "bound_hub_credential_store" in source
    assert "resolve_workspace_jira_edition" in source
    bare = source.replace("bound_hub_credential_store", "")
    assert "bound_env_hub_credential_store" not in bare


def test_load_settings_xor_constraint_remains_for_process_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Process-wide env XOR remains (#568 4B); coexistence is via workspace SQL."""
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


def test_mcp_test_design_binding_passes_process_catalog_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from composition.mcp import test_design as mcp_td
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
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_catalog")

    seen: list[str] = []

    def _capture(settings_arg, *, workspace_id: str, **_kwargs):
        seen.append(workspace_id)

        class _Reg:
            providers = ("github",)

        return _Reg()

    monkeypatch.setattr(
        "composition.container.build_test_design_sources", _capture
    )
    binding = mcp_td.build_mcp_test_design_binding(settings)
    assert binding.start_providers == ("github",)
    assert seen == ["ws_catalog"]


def test_chat_ask_build_prefers_caller_workspace_for_test_design_sources() -> None:
    """Chat uses the ask workspace; process catalog is only the None fallback (#568)."""
    source = (COMPOSITION / "container.py").read_text(encoding="utf-8")
    assert "build_test_design_sources(" in source
    assert "_require_workspace_id(settings)" in source
    assert "test_design_sources = build_test_design_sources(" in source
    idx = source.index("test_design_workspace_id = (")
    chunk = source[idx : idx + 280]
    assert "workspace_id" in chunk
    assert "if workspace_id is not None" in chunk
    assert "else _require_workspace_id(settings)" in chunk
    assert "workspace_id=test_design_workspace_id" in chunk
    assert "workspace_id=_require_workspace_id(settings)" not in chunk
