"""Shared HTTPS gate for workspace Data Center base URLs (#570 seam 4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.errors import JiraInsecureBaseUrlError
from composition import load_runtime_settings
from composition.jira.edition import (
    require_https_jira_base_url,
    resolve_workspace_jira_base_url,
)
from domain.jira.workspace_config import WorkspaceJiraConfig
from infrastructure.connectors.jira.sql_workspace_config import (
    SqlWorkspaceJiraConfigStore,
)
from presentation.http.deps import get_settings


def test_require_https_rejects_http() -> None:
    with pytest.raises(JiraInsecureBaseUrlError, match="HTTPS"):
        require_https_jira_base_url("http://jira.internal.example")


def test_require_https_allows_https() -> None:
    assert (
        require_https_jira_base_url("https://jira.example.com/jira")
        == "https://jira.example.com/jira"
    )


def test_resolve_blocks_legacy_http_even_when_allow_http_env_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlWorkspaceJiraConfigStore(path)
    monkeypatch.setenv("JIRA_DC_ALLOW_HTTP", "true")
    store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="http://legacy.jira.example",
            url_provenance="legacy_http_grandfathered",
            version=0,
        ),
        expected_version=0,
    )
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(path))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_a")
    monkeypatch.setenv("DOMAIN_TOOL_PACKS", "")
    get_settings.cache_clear()
    settings = load_runtime_settings()
    with pytest.raises(JiraInsecureBaseUrlError, match="HTTPS"):
        resolve_workspace_jira_base_url(
            settings, workspace_id="ws_a", config_store=store
        )


def test_resolve_returns_https_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlWorkspaceJiraConfigStore(path)
    store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="https://jira.example.com",
            url_provenance="hub_admin",
            version=0,
        ),
        expected_version=0,
    )
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(path))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_a")
    monkeypatch.setenv("DOMAIN_TOOL_PACKS", "")
    get_settings.cache_clear()
    settings = load_runtime_settings()
    assert (
        resolve_workspace_jira_base_url(
            settings, workspace_id="ws_a", config_store=store
        )
        == "https://jira.example.com"
    )
