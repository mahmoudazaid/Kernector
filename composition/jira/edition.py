"""Hub workspace Jira edition resolution (#567 / #496 Story A seam 3).

Hub Cloud/Data Center routing reads edition from the workspace SQL row, not from
process-wide ``Settings.jira_data_center``. Test Design (#568), MCP, Xray, and
project connectors (#569) import this module. Env/JSON composition remains for
explicit headless/local entry points only.
"""

from __future__ import annotations

from application.errors import JiraEditionNotSelectedError
from domain.jira.ports import WorkspaceJiraConfigStore
from domain.jira.workspace_config import JiraEdition
from infrastructure.config import Settings
from infrastructure.connectors.jira.sql_workspace_config import SqlWorkspaceJiraConfigStore


def _default_config_store(settings: Settings) -> SqlWorkspaceJiraConfigStore:
    path = settings.document_catalog.sql_path
    if path is None:
        from application.errors import ConfigurationError

        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    return SqlWorkspaceJiraConfigStore(path)


def resolve_workspace_jira_edition(
    settings: Settings,
    *,
    workspace_id: str,
    config_store: WorkspaceJiraConfigStore | None = None,
) -> JiraEdition | None:
    """Return the Hub edition for ``workspace_id``, or ``None`` when unset/absent."""
    store = config_store if config_store is not None else _default_config_store(settings)
    config = store.get(workspace_id)
    if config is None:
        return None
    return config.edition


def resolve_workspace_jira_base_url(
    settings: Settings,
    *,
    workspace_id: str,
    config_store: WorkspaceJiraConfigStore | None = None,
) -> str | None:
    """Return the Hub Data Center base URL for ``workspace_id``, or ``None``."""
    store = config_store if config_store is not None else _default_config_store(settings)
    config = store.get(workspace_id)
    if config is None or config.edition != "data_center":
        return None
    return config.base_url


def require_workspace_jira_edition(
    settings: Settings,
    *,
    workspace_id: str,
    config_store: WorkspaceJiraConfigStore | None = None,
) -> JiraEdition:
    """Return the Hub edition or raise ``JiraEditionNotSelectedError`` (fail-closed)."""
    edition = resolve_workspace_jira_edition(
        settings, workspace_id=workspace_id, config_store=config_store
    )
    if edition is None:
        raise JiraEditionNotSelectedError(
            "Select a Jira edition for this workspace before continuing."
        )
    return edition


def hub_jira_adapter_kind(
    settings: Settings,
    *,
    workspace_id: str,
    config_store: WorkspaceJiraConfigStore | None = None,
) -> JiraEdition:
    """Factory selector for Hub Jira adapters: ``cloud`` or ``data_center``."""
    return require_workspace_jira_edition(
        settings, workspace_id=workspace_id, config_store=config_store
    )
