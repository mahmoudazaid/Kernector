"""Ports for work-item configuration discovery (#410)."""

from __future__ import annotations

from typing import Protocol

from application.work_items.models import (
    CreateConfiguration,
    EditConfiguration,
    ProjectConfiguration,
    TransitionConfiguration,
    WorkItemCaller,
)


class WorkItemAccessAuthorizer(Protocol):
    """Workspace membership and project authorization for discovery.

    Implementations raise ``PermissionDeniedError`` (or a missing-configuration
    error when the workspace has no provider selection) and never return a
    boolean the caller could forget to check.
    """

    def authorize_workspace(self, caller: WorkItemCaller) -> None: ...

    def authorize_project(self, caller: WorkItemCaller, project: str) -> None: ...


class WorkItemConfigurationDiscovery(Protocol):
    """Provider-agnostic, read-only configuration discovery for one workspace.

    ``project`` arguments are provider project references the use case has
    already authorized. Failures surface as ``domain.errors`` connector types or
    ``application.work_items.errors`` types; the use case normalizes them.
    """

    def owning_project(self, work_item: str) -> str:
        """Return the project reference that owns ``work_item``."""
        ...

    def project_configuration(self, project: str) -> ProjectConfiguration: ...

    def create_configuration(
        self, project: str, work_item_type: str, search: str | None
    ) -> CreateConfiguration: ...

    def edit_configuration(
        self, work_item: str, project: str, search: str | None
    ) -> EditConfiguration: ...

    def transition_configuration(
        self, work_item: str, project: str
    ) -> TransitionConfiguration: ...
