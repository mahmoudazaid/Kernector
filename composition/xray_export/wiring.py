"""Build the workspace-routed Xray importer (#569)."""

from __future__ import annotations

from typing import Protocol

from application.errors import (
    JiraEditionNotSelectedError,
    JiraReauthorizationRequiredError,
    JiraSetupRequiredError,
    SourceNotConnectedError,
    XrayUnauthorizedDestinationError,
)
from composition.jira.edition import (
    resolve_workspace_jira_base_url,
    resolve_workspace_jira_edition,
)
from domain.jira.ports import WorkspaceJiraConfigStore
from domain.ports import XrayIssueLookup, XrayTestImporter, XrayTestUpdater
from infrastructure.config import Settings
from infrastructure.connectors.xray.schema import XraySchemaCache

# Process-wide: keyed by (deployment, base_url, project_key), metadata only.
_SCHEMA_CACHE = XraySchemaCache()

# Process Xray Cloud API keys are issued for one Jira site. Pin client_id → site.
_XRAY_CLOUD_CLIENT_SITES: dict[str, str] = {}

_SETUP_MESSAGE = "Configure a Jira Data Center base URL for this workspace before continuing."
_NOT_CONNECTED = "Connect Jira for this workspace before using Xray."
_CLOUD_CREDS = "Xray Cloud client credentials are not configured."
_CLOUD_SITE_MISMATCH = (
    "Xray Cloud credentials are bound to a different Jira Cloud site than this workspace."
)


class XrayClient(XrayTestImporter, XrayIssueLookup, XrayTestUpdater, Protocol):
    """Both deployment adapters create, look up and update tests (#398)."""


def build_xray_importer(
    settings: Settings,
    *,
    workspace_id: str,
    cache: XraySchemaCache | None = None,
    config_store: WorkspaceJiraConfigStore | None = None,
) -> XrayClient | None:
    """Return the workspace-routed importer, or ``None`` when Xray is disabled.

    Cloud vs Server is selected from the workspace Hub Jira edition. Process
    ``XRAY_DEPLOYMENT`` and ``JIRA_DC_TOKEN`` never choose the adapter.
    """
    xray = settings.xray
    if not xray.configured or xray.project_key is None:
        return None
    schema_cache = cache or _SCHEMA_CACHE
    edition = resolve_workspace_jira_edition(
        settings, workspace_id=workspace_id, config_store=config_store
    )
    if edition is None:
        raise JiraEditionNotSelectedError(
            "Select a Jira edition for this workspace before continuing."
        )
    if edition == "data_center":
        return _build_server_importer(
            settings,
            workspace_id=workspace_id,
            project_key=xray.project_key,
            link_type=xray.link_type,
            schema_cache=schema_cache,
            config_store=config_store,
        )
    return _build_cloud_importer(
        settings,
        workspace_id=workspace_id,
        project_key=xray.project_key,
        link_type=xray.link_type,
        schema_cache=schema_cache,
    )


def _build_server_importer(
    settings: Settings,
    *,
    workspace_id: str,
    project_key: str,
    link_type: str,
    schema_cache: XraySchemaCache,
    config_store: WorkspaceJiraConfigStore | None,
) -> XrayClient:
    from composition.jira.data_center_hub import (
        bound_hub_credential_store,
        resolve_hub_bearer_token,
    )
    from infrastructure.connectors.xray.server import XrayServerImporter

    base_url = resolve_workspace_jira_base_url(
        settings, workspace_id=workspace_id, config_store=config_store
    )
    if not base_url:
        raise JiraSetupRequiredError(_SETUP_MESSAGE)
    try:
        store = bound_hub_credential_store(settings, workspace_id=workspace_id)
        view = store.load()
    except JiraReauthorizationRequiredError:
        raise
    if view is None or not view.has_secret or view.reauthorization_required:
        raise SourceNotConnectedError(_NOT_CONNECTED)
    token = resolve_hub_bearer_token(store, settings=settings)
    return XrayServerImporter(
        base_url=base_url,
        token=token,
        project_key=project_key,
        link_type=link_type,
        cache=schema_cache,
    )


def _build_cloud_importer(
    settings: Settings,
    *,
    workspace_id: str,
    project_key: str,
    link_type: str,
    schema_cache: XraySchemaCache,
) -> XrayClient:
    from composition.jira.cloud import _bound_jira_grant_store
    from infrastructure.connectors.xray.cloud import XrayCloudImporter

    connection = _bound_jira_grant_store(settings, workspace_id=workspace_id).load()
    if connection is None or connection.site is None:
        raise SourceNotConnectedError(_NOT_CONNECTED)
    site = connection.site
    xray = settings.xray
    if xray.client_id is None or xray.client_secret is None:
        raise SourceNotConnectedError(_CLOUD_CREDS)
    _bind_process_cloud_client_to_site(xray.client_id, site.cloud_id)
    return XrayCloudImporter(
        base_url=xray.cloud_base_url,
        client_id=xray.client_id,
        client_secret=xray.client_secret,
        project_key=project_key,
        link_type=link_type,
        cache=schema_cache,
    )


def _bind_process_cloud_client_to_site(client_id: str, site_id: str) -> None:
    """Pin process Xray Cloud credentials to the first authorized Jira site."""
    bound = _XRAY_CLOUD_CLIENT_SITES.get(client_id)
    if bound is None:
        _XRAY_CLOUD_CLIENT_SITES[client_id] = site_id
        return
    if bound != site_id:
        raise XrayUnauthorizedDestinationError(_CLOUD_SITE_MISMATCH)


def reset_xray_cloud_client_site_bindings() -> None:
    """Clear process Cloud client→site pins (tests only)."""
    _XRAY_CLOUD_CLIENT_SITES.clear()
