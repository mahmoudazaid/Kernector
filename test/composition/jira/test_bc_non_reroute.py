"""B/C surfaces must not silently switch to Hub workspace edition (#567 seam 3)."""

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
                alias.name in {"edition", "resolve_workspace_jira_edition", "hub_jira_adapter_kind"}
                for alias in node.names
            ):
                return True
        if isinstance(node, ast.Import):
            for alias in node.names:
                if "jira.edition" in alias.name:
                    return True
    return False


def test_test_design_sources_do_not_import_hub_edition_resolver() -> None:
    paths = [
        COMPOSITION / "test_design" / "facade.py",
        COMPOSITION / "test_design" / "sources.py",
        COMPOSITION / "test_design" / "jira_cloud_source.py",
        COMPOSITION / "test_design" / "jira_data_center_source.py",
    ]
    for path in paths:
        if not path.exists():
            continue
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


def test_test_design_hub_project_keys_use_env_bound_store() -> None:
    path = COMPOSITION / "container.py"
    source = path.read_text(encoding="utf-8")
    assert "bound_env_hub_credential_store" in source
    bare = source.replace("bound_env_hub_credential_store", "")
    assert "bound_hub_credential_store" not in bare


def test_load_settings_xor_constraint_remains_for_bc_process_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stories B/C still rely on process-wide env XOR until their cutover."""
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
