"""Hub workspace Jira edition resolver + factories (#567 / #496 Story A seam 3)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from application.errors import JiraEditionNotSelectedError
from composition.jira.edition import (
    hub_jira_adapter_kind,
    require_workspace_jira_edition,
    resolve_workspace_jira_edition,
)
from domain.jira.workspace_config import WorkspaceJiraConfig
from infrastructure.config import load_settings
from infrastructure.connectors.jira.sql_workspace_config import SqlWorkspaceJiraConfigStore


def _settings(tmp_path: Path):
    settings = load_settings()
    return replace(
        settings,
        document_catalog=replace(
            settings.document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
        ),
    )


def _save(
    store: SqlWorkspaceJiraConfigStore,
    *,
    workspace_id: str,
    edition: str | None,
    base_url: str | None = None,
    url_provenance: str | None = None,
) -> WorkspaceJiraConfig:
    return store.save(
        WorkspaceJiraConfig(
            workspace_id=workspace_id,
            edition=edition,  # type: ignore[arg-type]
            base_url=base_url,
            url_provenance=url_provenance,  # type: ignore[arg-type]
            version=0,
        ),
        expected_version=0,
    )


def test_resolve_returns_none_when_row_absent(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")

    assert (
        resolve_workspace_jira_edition(
            settings, workspace_id="ws_a", config_store=store
        )
        is None
    )


def test_resolve_returns_none_when_edition_unset(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    _save(store, workspace_id="ws_a", edition=None)

    assert (
        resolve_workspace_jira_edition(
            settings, workspace_id="ws_a", config_store=store
        )
        is None
    )


def test_resolve_returns_cloud_edition(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    _save(store, workspace_id="ws_a", edition="cloud")

    assert (
        resolve_workspace_jira_edition(
            settings, workspace_id="ws_a", config_store=store
        )
        == "cloud"
    )


def test_resolve_returns_data_center_edition(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    _save(
        store,
        workspace_id="ws_a",
        edition="data_center",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )

    assert (
        resolve_workspace_jira_edition(
            settings, workspace_id="ws_a", config_store=store
        )
        == "data_center"
    )


def test_require_fails_closed_when_edition_unset(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")

    with pytest.raises(JiraEditionNotSelectedError):
        require_workspace_jira_edition(
            settings, workspace_id="ws_a", config_store=store
        )


def test_hub_adapter_kind_selects_cloud_factory(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    _save(store, workspace_id="ws_a", edition="cloud")

    assert (
        hub_jira_adapter_kind(settings, workspace_id="ws_a", config_store=store)
        == "cloud"
    )


def test_hub_adapter_kind_selects_data_center_factory(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    _save(
        store,
        workspace_id="ws_a",
        edition="data_center",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )

    assert (
        hub_jira_adapter_kind(settings, workspace_id="ws_a", config_store=store)
        == "data_center"
    )


def test_hub_adapter_kind_fails_closed_when_unset(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")

    with pytest.raises(JiraEditionNotSelectedError):
        hub_jira_adapter_kind(settings, workspace_id="ws_a", config_store=store)


def test_hub_routing_ignores_process_env_data_center_flag(tmp_path: Path) -> None:
    """Hub edition comes from SQL even when process Settings still looks Cloud-only."""
    settings = _settings(tmp_path)
    assert settings.jira_data_center is None
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    _save(
        store,
        workspace_id="ws_a",
        edition="data_center",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )

    assert (
        hub_jira_adapter_kind(settings, workspace_id="ws_a", config_store=store)
        == "data_center"
    )
