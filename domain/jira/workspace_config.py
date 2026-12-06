"""Per-workspace Hub Jira configuration contracts (#567 / #496 Story A)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from domain.errors import DomainValidationError
from domain.providers.connection_url import (
    ConnectionUrlError,
    _join_http_url,
    _split_absolute_http_url,
)

JiraEdition = Literal["cloud", "data_center"]
JiraUrlProvenance = Literal["hub_admin", "env_backfill", "legacy_http_grandfathered"]


def _require_workspace_id(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DomainValidationError("workspace_id must be a non-empty string")
    return value.strip()


def _normalize_base_url(raw: str, *, allow_http: bool) -> str:
    """Accept absolute https (or http when allowed); strip trailing slash."""
    allowed = "an absolute https URL" + (" (or http)" if allow_http else "")
    message = (
        f"base_url must be {allowed} without credentials, query, or fragment"
    )
    try:
        scheme, host, port, path = _split_absolute_http_url(raw.strip())
    except ConnectionUrlError as error:
        raise DomainValidationError(message) from error
    schemes = {"https", "http"} if allow_http else {"https"}
    if scheme not in schemes or not host:
        raise DomainValidationError(message)
    return _join_http_url(scheme, host, port, path).rstrip("/")


@dataclass(frozen=True, slots=True)
class WorkspaceJiraConfig:
    """One Hub Jira configuration row for a workspace."""

    workspace_id: str
    edition: JiraEdition | None
    base_url: str | None
    url_provenance: JiraUrlProvenance | None
    version: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "workspace_id", _require_workspace_id(self.workspace_id))
        if not isinstance(self.version, int) or isinstance(self.version, bool):
            raise DomainValidationError("version must be an integer")
        if self.version < 0:
            raise DomainValidationError("version must be >= 0")

        if self.edition is None:
            if self.base_url is not None or self.url_provenance is not None:
                raise DomainValidationError(
                    "base_url and url_provenance must be null when edition is unset"
                )
            return

        if self.edition == "cloud":
            if self.base_url is not None or self.url_provenance is not None:
                raise DomainValidationError(
                    "base_url and url_provenance must be null when edition is cloud"
                )
            return

        if self.edition != "data_center":
            raise DomainValidationError(
                "edition must be cloud, data_center, or null"
            )

        if self.base_url is None or not isinstance(self.base_url, str) or not self.base_url.strip():
            raise DomainValidationError(
                "base_url is required when edition is data_center"
            )
        allow_http = self.url_provenance == "legacy_http_grandfathered"
        if self.url_provenance is not None and self.url_provenance not in {
            "hub_admin",
            "env_backfill",
            "legacy_http_grandfathered",
        }:
            raise DomainValidationError("url_provenance is invalid")
        normalized = _normalize_base_url(self.base_url.strip(), allow_http=allow_http)
        if (
            self.url_provenance == "legacy_http_grandfathered"
            and not normalized.startswith("http://")
        ):
            raise DomainValidationError(
                "url_provenance legacy_http_grandfathered requires an http base_url"
            )
        object.__setattr__(self, "base_url", normalized)


@dataclass(frozen=True, slots=True)
class SafeWorkspaceJiraConfigView:
    """Read model for Hub Jira configuration GET responses.

    Non-managers never see ``url_provenance``; grandfather state is exposed only
    as ``http_grandfather_warning`` for read-only UI copy.
    """

    workspace_id: str
    edition: JiraEdition | None
    base_url: str | None
    version: int
    url_provenance: JiraUrlProvenance | None
    http_grandfather_warning: bool


def safe_workspace_jira_config_view(
    config: WorkspaceJiraConfig,
    *,
    include_sensitive: bool,
) -> SafeWorkspaceJiraConfigView:
    """Project *config* for Hub reads; strip provenance unless *include_sensitive*."""
    grandfather = config.url_provenance == "legacy_http_grandfathered"
    return SafeWorkspaceJiraConfigView(
        workspace_id=config.workspace_id,
        edition=config.edition,
        base_url=config.base_url,
        version=config.version,
        url_provenance=config.url_provenance if include_sensitive else None,
        http_grandfather_warning=grandfather,
    )
