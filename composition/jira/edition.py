"""Hub workspace Jira edition resolution (#567 / #496 Story A seam 3).

Hub Cloud/Data Center routing reads edition from the workspace SQL row, not from
process-wide ``Settings.jira_data_center``. Test Design (#568), MCP, Xray, and
project connectors (#569) import this module. Shared HTTPS gate for Data Center
base URLs is enforced here for Hub, Test Design, MCP, and Xray Server (#570).
Env/JSON composition remains for explicit headless/local entry points only.
"""

from __future__ import annotations

from application.errors import JiraEditionNotSelectedError, JiraInsecureBaseUrlError
from domain.jira.ports import WorkspaceJiraConfigStore
from domain.jira.workspace_config import JiraEdition
from infrastructure.config import Settings
from infrastructure.connectors.jira.sql_workspace_config import SqlWorkspaceJiraConfigStore

_INSECURE_URL_MESSAGE = (
    "This workspace's Jira Data Center URL uses HTTP. Ask a Workspace Admin to "
    "update the URL to HTTPS before continuing."
)


def _default_config_store(settings: Settings) -> SqlWorkspaceJiraConfigStore:
    path = settings.document_catalog.sql_path
    if path is None:
        from application.errors import ConfigurationError

        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    return SqlWorkspaceJiraConfigStore(path)


def require_https_jira_base_url(base_url: str) -> str:
    """Reject ``http://`` Data Center URLs before outbound I/O or credential use."""
    normalized = base_url.strip()
    if normalized.lower().startswith("http://"):
        raise JiraInsecureBaseUrlError(_INSECURE_URL_MESSAGE)
    return normalized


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
    """Return the Hub Data Center base URL for ``workspace_id``, or ``None``.

    Raises ``JiraInsecureBaseUrlError`` when a stored URL is ``http://`` so Hub,
    Test Design, MCP, and Xray Server fail before network or credential use.
    ``JIRA_DC_ALLOW_HTTP`` does not bypass this gate.
    """
    store = config_store if config_store is not None else _default_config_store(settings)
    config = store.get(workspace_id)
    if config is None or config.edition != "data_center":
        return None
    if config.base_url is None:
        return None
    return require_https_jira_base_url(config.base_url)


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
