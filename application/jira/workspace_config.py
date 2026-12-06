"""Get and put Hub per-workspace Jira configuration (#567 / #496 Story A)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from application.errors import (
    InputRejectedError,
    JiraDisconnectRequiredError,
    JiraStaleConfigurationVersionError,
)
from domain.errors import DomainValidationError
from domain.jira.ports import (
    WorkspaceJiraConfigStore,
    WorkspaceJiraConfigVersionConflictError,
)
from domain.jira.workspace_config import (
    JiraEdition,
    SafeWorkspaceJiraConfigView,
    WorkspaceJiraConfig,
    safe_workspace_jira_config_view,
)

__all__ = [
    "GetWorkspaceJiraConfig",
    "PutWorkspaceJiraConfig",
    "PutWorkspaceJiraConfigRequest",
    "WorkspaceJiraConnectionProbe",
]


class WorkspaceJiraConnectionProbe(Protocol):
    """Read-only check for an active Hub Jira Cloud grant or DC credential."""

    def has_cloud_grant(self, workspace_id: str) -> bool: ...

    def has_dc_credential(self, workspace_id: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class PutWorkspaceJiraConfigRequest:
    """CAS write for Hub Jira configuration. PUT accepts HTTPS only until Story D."""

    workspace_id: str
    edition: JiraEdition
    base_url: str | None
    expected_version: int


class GetWorkspaceJiraConfig:
    """Return the safe Hub configuration view; absent rows are not written."""

    def __init__(self, *, config_store: WorkspaceJiraConfigStore) -> None:
        self._config_store = config_store

    def execute(
        self,
        workspace_id: str,
        *,
        include_sensitive: bool,
    ) -> SafeWorkspaceJiraConfigView:
        config = self._config_store.get(workspace_id)
        if config is None:
            return SafeWorkspaceJiraConfigView(
                workspace_id=workspace_id.strip(),
                edition=None,
                base_url=None,
                version=0,
                url_provenance=None,
                http_grandfather_warning=False,
            )
        return safe_workspace_jira_config_view(
            config, include_sensitive=include_sensitive
        )


class PutWorkspaceJiraConfig:
    """Persist Hub Jira edition/URL with CAS and disconnect-required guards."""

    def __init__(
        self,
        *,
        config_store: WorkspaceJiraConfigStore,
        connection_probe: WorkspaceJiraConnectionProbe,
    ) -> None:
        self._config_store = config_store
        self._connection_probe = connection_probe

    def execute(
        self,
        request: PutWorkspaceJiraConfigRequest,
        *,
        include_sensitive: bool,
    ) -> SafeWorkspaceJiraConfigView:
        current = self._config_store.get(request.workspace_id)
        try:
            desired = _desired_config(request, current=current)
        except DomainValidationError as error:
            raise InputRejectedError(str(error)) from error
        _require_disconnect_cleared(
            current,
            desired,
            connection_probe=self._connection_probe,
        )
        try:
            saved = self._config_store.save(
                desired, expected_version=request.expected_version
            )
        except WorkspaceJiraConfigVersionConflictError as error:
            raise JiraStaleConfigurationVersionError(
                "Jira configuration was updated elsewhere; refresh and retry."
            ) from error
        return safe_workspace_jira_config_view(
            saved, include_sensitive=include_sensitive
        )


def _desired_config(
    request: PutWorkspaceJiraConfigRequest,
    *,
    current: WorkspaceJiraConfig | None,
) -> WorkspaceJiraConfig:
    if request.edition == "cloud":
        return WorkspaceJiraConfig(
            workspace_id=request.workspace_id,
            edition="cloud",
            base_url=None,
            url_provenance=None,
            version=0,
        )
    provenance: Literal["hub_admin", "env_backfill", "legacy_http_grandfathered"] = (
        "hub_admin"
    )
    if (
        current is not None
        and current.edition == "data_center"
        and current.base_url is not None
        and current.url_provenance is not None
        and request.base_url is not None
    ):
        # Same normalized URL keeps the stored provenance so grandfathered
        # http:// rows can be re-PUT before PAT/OAuth without Story D HTTPS.
        try:
            with_current_provenance = WorkspaceJiraConfig(
                workspace_id=request.workspace_id,
                edition="data_center",
                base_url=request.base_url,
                url_provenance=current.url_provenance,
                version=0,
            )
        except DomainValidationError:
            with_current_provenance = None
        if (
            with_current_provenance is not None
            and with_current_provenance.base_url == current.base_url
        ):
            provenance = current.url_provenance
    return WorkspaceJiraConfig(
        workspace_id=request.workspace_id,
        edition="data_center",
        base_url=request.base_url,
        url_provenance=provenance,
        version=0,
    )


def _require_disconnect_cleared(
    current: WorkspaceJiraConfig | None,
    desired: WorkspaceJiraConfig,
    *,
    connection_probe: WorkspaceJiraConnectionProbe,
) -> None:
    workspace_id = desired.workspace_id
    has_cloud = connection_probe.has_cloud_grant(workspace_id)
    has_dc = connection_probe.has_dc_credential(workspace_id)
    if not has_cloud and not has_dc:
        return

    current_edition = current.edition if current is not None else None
    current_url = current.base_url if current is not None else None

    if current_edition is None:
        if desired.edition == "data_center" and has_cloud:
            raise JiraDisconnectRequiredError(_DISCONNECT_MESSAGE)
        if desired.edition == "cloud" and has_dc:
            raise JiraDisconnectRequiredError(_DISCONNECT_MESSAGE)
        return

    if current_edition != desired.edition:
        raise JiraDisconnectRequiredError(_DISCONNECT_MESSAGE)

    if (
        desired.edition == "data_center"
        and current_edition == "data_center"
        and desired.base_url != current_url
    ):
        raise JiraDisconnectRequiredError(_DISCONNECT_MESSAGE)


_DISCONNECT_MESSAGE = (
    "Disconnect the Jira connector before changing edition or Data Center URL."
)
