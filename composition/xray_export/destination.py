"""Authorize Xray destination by resolved Jira site/instance + project (#569)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from application.errors import (
    JiraEditionNotSelectedError,
    JiraSetupRequiredError,
    SourceNotConnectedError,
    XrayUnauthorizedDestinationError,
)
from composition.jira.edition import (
    resolve_workspace_jira_base_url,
    resolve_workspace_jira_edition,
)
from domain.jira.ports import WorkspaceJiraConfigStore
from infrastructure.config import Settings

_UNAUTHORIZED = (
    "The Xray destination project is not authorized for this workspace connection."
)
_SETUP = "Configure a Jira Data Center base URL for this workspace before continuing."
_NOT_CONNECTED = "Connect Jira for this workspace before using Xray."


@dataclass(frozen=True, slots=True)
class AuthorizedXrayDestination:
    """Resolved Jira site/instance and project key allowed for destination I/O."""

    site_id: str
    site_url: str
    project_key: str


def authorize_xray_destination(
    settings: Settings,
    *,
    workspace_id: str,
    project_key: str,
    caller_project_keys: Collection[str],
    config_store: WorkspaceJiraConfigStore | None = None,
) -> AuthorizedXrayDestination:
    """Fail closed unless ``project_key`` is in selection ∩ caller scope for the site."""
    key = project_key.strip()
    edition = resolve_workspace_jira_edition(
        settings, workspace_id=workspace_id, config_store=config_store
    )
    if edition is None:
        raise JiraEditionNotSelectedError(
            "Select a Jira edition for this workspace before continuing."
        )
    if edition == "data_center":
        site_id, site_url, selected = _data_center_selection(
            settings, workspace_id=workspace_id, config_store=config_store
        )
    else:
        site_id, site_url, selected = _cloud_selection(
            settings, workspace_id=workspace_id
        )
    allowed = frozenset(selected) & frozenset(
        item.strip() for item in caller_project_keys if item and item.strip()
    )
    if not selected or key not in allowed:
        raise XrayUnauthorizedDestinationError(_UNAUTHORIZED)
    return AuthorizedXrayDestination(
        site_id=site_id, site_url=site_url, project_key=key
    )


@dataclass(frozen=True, slots=True)
class WorkspaceJiraSelection:
    """Hub-selected Jira site and project keys for one workspace."""

    edition: str
    site_id: str
    site_url: str
    project_keys: tuple[str, ...]


def workspace_jira_selection(
    settings: Settings,
    *,
    workspace_id: str,
    config_store: WorkspaceJiraConfigStore | None = None,
) -> WorkspaceJiraSelection:
    """Return the Hub-selected site and project keys, failing closed when unset.

    Raises:
        JiraEditionNotSelectedError: The workspace has no Jira edition.
        JiraSetupRequiredError / SourceNotConnectedError: Edition set but the
            base URL or credential is missing.
    """
    edition = resolve_workspace_jira_edition(
        settings, workspace_id=workspace_id, config_store=config_store
    )
    if edition is None:
        raise JiraEditionNotSelectedError(
            "Select a Jira edition for this workspace before continuing."
        )
    if edition == "data_center":
        site_id, site_url, selected = _data_center_selection(
            settings, workspace_id=workspace_id, config_store=config_store
        )
    else:
        site_id, site_url, selected = _cloud_selection(
            settings, workspace_id=workspace_id
        )
    return WorkspaceJiraSelection(edition, site_id, site_url, selected)


def _cloud_selection(
    settings: Settings, *, workspace_id: str
) -> tuple[str, str, tuple[str, ...]]:
    from composition.jira.cloud import _bound_jira_grant_store

    connection = _bound_jira_grant_store(settings, workspace_id=workspace_id).load()
    if connection is None or connection.site is None:
        raise SourceNotConnectedError(_NOT_CONNECTED)
    site = connection.site
    return site.cloud_id, site.site_url, tuple(connection.project_keys)


def _data_center_selection(
    settings: Settings,
    *,
    workspace_id: str,
    config_store: WorkspaceJiraConfigStore | None,
) -> tuple[str, str, tuple[str, ...]]:
    from composition.jira.data_center_hub import bound_hub_credential_store
    from infrastructure.connectors.jira.data_center import configured_instance_id

    base_url = resolve_workspace_jira_base_url(
        settings, workspace_id=workspace_id, config_store=config_store
    )
    if not base_url:
        raise JiraSetupRequiredError(_SETUP)
    store = bound_hub_credential_store(settings, workspace_id=workspace_id)
    view = store.load()
    if view is None:
        raise SourceNotConnectedError(_NOT_CONNECTED)
    return (
        configured_instance_id(base_url),
        base_url.rstrip("/"),
        tuple(view.project_keys),
    )
