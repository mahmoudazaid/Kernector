"""Outbound ports for Hub per-workspace Jira configuration (#567)."""

from __future__ import annotations

from typing import Protocol

from domain.jira.workspace_config import WorkspaceJiraConfig

__all__ = [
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
