"""Settings-driven wiring for Hub Jira env → workspace config backfill (#567)."""

from __future__ import annotations

from application.jira.backfill_workspace_config import (
    BackfillWorkspaceJiraConfigFromEnv,
    BackfillWorkspaceJiraConfigResult,
    JiraEnvBackfillInput,
)
from infrastructure.auth.sql_store import SqlAuthStore
from infrastructure.config import Settings
from infrastructure.connectors.jira.sql_workspace_config import SqlWorkspaceJiraConfigStore


def _extra_workspace_ids_from_settings(settings: Settings) -> tuple[str, ...]:
    """Catalog owner plus every workspace that already has auth memberships."""
    extras: set[str] = set()
    owner = settings.document_catalog.workspace_id
    if owner and str(owner).strip():
        extras.add(str(owner).strip())
    auth_path = settings.auth.sql_path
    if auth_path is not None:
        extras.update(SqlAuthStore(auth_path).list_membership_workspace_ids())
    return tuple(sorted(extras))


def jira_env_backfill_input_from_settings(settings: Settings) -> JiraEnvBackfillInput:
    """Map runtime Settings into oneshot seed inputs (Cloud XOR Data Center)."""
    extra = _extra_workspace_ids_from_settings(settings)

    dc = settings.jira_data_center
    if dc is not None and dc.base_url:
        return JiraEnvBackfillInput(
            edition="data_center",
            base_url=dc.base_url,
            allow_http=bool(dc.allow_http),
            extra_workspace_ids=extra,
        )

    oauth = settings.jira_oauth
    if oauth.client_id:
        return JiraEnvBackfillInput(
            edition="cloud",
            base_url=None,
            allow_http=False,
            extra_workspace_ids=extra,
        )

    return JiraEnvBackfillInput(
        edition=None,
        base_url=None,
        allow_http=False,
        extra_workspace_ids=extra,
    )


def backfill_workspace_jira_config_from_settings(
    settings: Settings,
) -> BackfillWorkspaceJiraConfigResult:
    """Run the oneshot against the catalog SQLite path from Settings."""
    catalog = settings.document_catalog
    if catalog.sql_path is None:
        raise ValueError("document_catalog.sql_path is required for Jira backfill")
    store = SqlWorkspaceJiraConfigStore(catalog.sql_path)
    return BackfillWorkspaceJiraConfigFromEnv(store=store).execute(
        jira_env_backfill_input_from_settings(settings)
    )
