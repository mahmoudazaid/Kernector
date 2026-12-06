"""Configured connectors and the scope kinds each one accepts.

Connection state changes at runtime (connect, first sync, disconnect), so the
stores are read on every lookup.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from composition.github.connection import _bound_github_connection_store
from composition.google_drive.connection import DEFAULT_GOOGLE_DRIVE_CONNECTION_ID
from composition.jira.cloud import _bound_jira_grant_store
from domain.knowledge import SourceType
from domain.project.ports import SourceScopeResolver
from infrastructure.config import Settings
from infrastructure.connectors.google_drive.sql_oauth import SqlDriveOAuthConnectionStore
from infrastructure.connectors.jira.data_center_state import JiraDataCenterStateStore


def configured_connectors(
    settings: Settings,
    *,
    workspace_id: str,
) -> dict[str, str]:
    """Return ``connector_id`` to catalog ``source_type`` for configured connectors."""
    github = str(SourceType.GITHUB)
    jira = str(SourceType.JIRA)
    drive = str(SourceType.GOOGLE_DRIVE)
    found: dict[str, str] = {}
    if settings.github.connector_id:
        found[settings.github.connector_id] = github
    github_oauth = _bound_github_connection_store(
        settings, workspace_id=workspace_id
    ).load()
    if github_oauth is not None and github_oauth.connector_id:
        found[github_oauth.connector_id] = github
    data_center = settings.jira_data_center
    if data_center is None:
        jira_oauth = _bound_jira_grant_store(
            settings, workspace_id=workspace_id
        ).load()
        if jira_oauth is not None and jira_oauth.connector_id:
            found[jira_oauth.connector_id] = jira
    else:
        state = JiraDataCenterStateStore(data_center.state_path).load()
        if state is not None and state.connector_id:
            found[state.connector_id] = jira
        # Hub product routes persist connector_id on the SQL credential row.
        # Bind to the env instance so a workspace URL that diverges from
        # JIRA_DC_BASE_URL does not register as the env-routed jira connector.
        try:
            from application.errors import ConfigurationError
            from composition.jira.data_center_hub import bound_env_hub_credential_store

            hub = bound_env_hub_credential_store(
                settings, workspace_id=workspace_id
            ).load()
        except ConfigurationError:
            hub = None
        if hub is not None and hub.connector_id:
            found[hub.connector_id] = jira
    drive_connection = SqlDriveOAuthConnectionStore(
        settings.google_oauth.token_path.with_suffix(".sqlite")
    ).load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
    if drive_connection is not None:
        found[drive_connection.connection_id] = drive
    return found


@dataclass(frozen=True, slots=True)
class ConfiguredConnectorScopeKinds:
    """Implements ``domain.project.ports.ConnectorScopeKinds``."""

    settings: Settings
    resolvers: Mapping[str, SourceScopeResolver]
    workspace_id: str

    def scope_kinds_for(self, connector_id: str) -> frozenset[str] | None:
        source_type = configured_connectors(
            self.settings, workspace_id=self.workspace_id
        ).get(connector_id)
        resolver = None if source_type is None else self.resolvers.get(source_type)
        return None if resolver is None else resolver.scope_kinds
