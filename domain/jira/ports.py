"""Outbound ports for Hub per-workspace Jira configuration (#567)."""

from __future__ import annotations

from typing import Protocol

from domain.jira.oauth_app import JiraOAuthAppConfig, JiraOAuthAppEdition
from domain.jira.workspace_config import WorkspaceJiraConfig

__all__ = [
    "JiraOAuthAppStore",
    "WorkspaceJiraConfigStore",
    "WorkspaceJiraConfigVersionConflictError",
]


class WorkspaceJiraConfigVersionConflictError(Exception):
    """Compare-and-swap saw a stale expected_version."""


class WorkspaceJiraConfigStore(Protocol):
    """Persist one Hub Jira configuration row per workspace with CAS versions."""

    def get(self, workspace_id: str) -> WorkspaceJiraConfig | None:
        """Return the configuration for ``workspace_id``, or ``None`` when absent."""

    def save(
        self,
        config: WorkspaceJiraConfig,
        *,
        expected_version: int,
    ) -> WorkspaceJiraConfig:
        """Insert or CAS-update; raise conflict when ``expected_version`` is stale."""


class JiraOAuthAppStore(Protocol):
    """Persist deployment-scoped Jira OAuth application non-secret settings (#570)."""

    def get(self, edition: JiraOAuthAppEdition) -> JiraOAuthAppConfig | None:
        """Return the app row for ``edition``, or ``None`` when absent."""

    def upsert(self, config: JiraOAuthAppConfig) -> JiraOAuthAppConfig:
        """Insert or replace the non-secret app row for ``config.edition``."""
