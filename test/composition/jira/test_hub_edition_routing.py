"""Hub mutations fail closed / route by workspace edition (#567 seam 3)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from application.errors import JiraEditionNotSelectedError
from composition.jira import cloud as jira_cloud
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


def _store(tmp_path: Path) -> SqlWorkspaceJiraConfigStore:
    return SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")


def _configure(
    store: SqlWorkspaceJiraConfigStore,
    *,
    workspace_id: str,
    edition: str | None,
    base_url: str | None = None,
    url_provenance: str | None = None,
) -> None:
    store.save(
        WorkspaceJiraConfig(
            workspace_id=workspace_id,
            edition=edition,  # type: ignore[arg-type]
            base_url=base_url,
            url_provenance=url_provenance,  # type: ignore[arg-type]
            version=0,
        ),
        expected_version=0,
    )


@pytest.mark.parametrize(
    "action",
    [
        "start_oauth",
        "complete_oauth",
        "list_sites",
        "put_site",
        "list_projects",
        "get_selection",
        "put_selection",
        "sync",
        "disconnect",
    ],
)
def test_hub_mutations_fail_closed_when_edition_unset(
    tmp_path: Path, action: str
) -> None:
    settings = _settings(tmp_path)
    workspace_id = "ws_a"
    # Ensure catalog exists but edition is unset.
    _store(tmp_path)

    with pytest.raises(JiraEditionNotSelectedError):
        if action == "start_oauth":
            jira_cloud.start_jira_oauth(
                settings, user_id="u1", workspace_id=workspace_id
            )
        elif action == "complete_oauth":
            jira_cloud.complete_jira_oauth(
                settings,
                state=None,
                code=None,
                error=None,
                user_id="u1",
                workspace_id=workspace_id,
            )
        elif action == "list_sites":
            jira_cloud.list_jira_sites(settings, workspace_id=workspace_id)
        elif action == "put_site":
            jira_cloud.put_jira_site(
                settings, workspace_id=workspace_id, cloud_id="cloud-1"
            )
        elif action == "list_projects":
            jira_cloud.list_jira_projects(settings, workspace_id=workspace_id)
        elif action == "get_selection":
            jira_cloud.get_jira_selection(settings, workspace_id=workspace_id)
        elif action == "put_selection":
            jira_cloud.put_jira_selection(
                settings, workspace_id=workspace_id, project_keys=("ABC",)
            )
        elif action == "sync":
            jira_cloud.sync_jira_oauth(settings, workspace_id=workspace_id)
        else:
            jira_cloud.disconnect_jira_oauth(settings, workspace_id=workspace_id)


def test_cloud_only_site_ops_reject_data_center_edition(tmp_path: Path) -> None:
    from application.errors import JiraDataCenterModeError

    settings = _settings(tmp_path)
    store = _store(tmp_path)
    _configure(
        store,
        workspace_id="ws_a",
        edition="data_center",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )

    with pytest.raises(JiraDataCenterModeError):
        jira_cloud.list_jira_sites(settings, workspace_id="ws_a")
    with pytest.raises(JiraDataCenterModeError):
        jira_cloud.put_jira_site(
            settings, workspace_id="ws_a", cloud_id="cloud-1"
        )
