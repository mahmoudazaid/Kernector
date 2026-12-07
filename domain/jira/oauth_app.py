"""Deployment-scoped Jira OAuth application settings (#570 / #496 Story D)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from domain.errors import DomainValidationError

JiraOAuthAppEdition = Literal["cloud", "data_center"]
JiraOAuthCredentialStatus = Literal["missing", "active", "disabled", "revoked"]

__all__ = [
    "JiraOAuthAppConfig",
    "JiraOAuthAppEdition",
    "JiraOAuthCredentialStatus",
    "ResolvedJiraOAuthApp",
    "SafeJiraOAuthAppView",
    "safe_jira_oauth_app_view",
]


def _require_non_empty(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DomainValidationError(f"{name} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True, slots=True)
class JiraOAuthAppConfig:
    """Non-secret deployment OAuth app row (secret lives in CredentialStore)."""

    edition: JiraOAuthAppEdition
    client_id: str
    redirect_uri: str
    frontend_redirect: str
    credential_id: str | None
    updated_at: str

    def __post_init__(self) -> None:
        if self.edition not in {"cloud", "data_center"}:
            raise DomainValidationError("edition must be cloud or data_center")
        object.__setattr__(
            self, "client_id", _require_non_empty("client_id", self.client_id)
        )
        object.__setattr__(
            self,
            "redirect_uri",
            _require_non_empty("redirect_uri", self.redirect_uri),
        )
        object.__setattr__(
            self,
            "frontend_redirect",
            _require_non_empty("frontend_redirect", self.frontend_redirect),
        )
        if self.credential_id is not None:
            object.__setattr__(
                self,
                "credential_id",
                _require_non_empty("credential_id", self.credential_id),
            )
        object.__setattr__(
            self, "updated_at", _require_non_empty("updated_at", self.updated_at)
        )


@dataclass(frozen=True, slots=True)
class SafeJiraOAuthAppView:
    """Admin/read model — never carries plaintext secrets."""

    edition: JiraOAuthAppEdition
    client_id: str | None
    redirect_uri: str | None
    frontend_redirect: str | None
    credential_status: JiraOAuthCredentialStatus
    credential_key_hint: str | None
    complete: bool
    updated_at: str | None


@dataclass(frozen=True, slots=True)
class ResolvedJiraOAuthApp:
    """Runtime OAuth app materialization for gateways (secret revealed once)."""

    edition: JiraOAuthAppEdition
    client_id: str
    client_secret: str
    redirect_uri: str
    frontend_redirect: str

    def __repr__(self) -> str:
        return (
            "ResolvedJiraOAuthApp("
            f"edition={self.edition!r}, client_id={self.client_id!r}, "
            "client_secret='***', "
            f"redirect_uri={self.redirect_uri!r}, "
            f"frontend_redirect={self.frontend_redirect!r})"
        )


def safe_jira_oauth_app_view(
    config: JiraOAuthAppConfig | None,
    *,
    edition: JiraOAuthAppEdition,
    credential_status: JiraOAuthCredentialStatus,
    credential_key_hint: str | None,
    complete: bool,
) -> SafeJiraOAuthAppView:
    """Project stored config into a secret-free admin card."""
    if edition not in {"cloud", "data_center"}:
        raise DomainValidationError("edition must be cloud or data_center")
    if config is None:
        return SafeJiraOAuthAppView(
            edition=edition,
            client_id=None,
            redirect_uri=None,
            frontend_redirect=None,
            credential_status=credential_status,
            credential_key_hint=None,
            complete=False,
            updated_at=None,
        )
    if config.edition != edition:
        raise DomainValidationError("config edition must match view edition")
    return SafeJiraOAuthAppView(
        edition=config.edition,
        client_id=config.client_id,
        redirect_uri=config.redirect_uri,
        frontend_redirect=config.frontend_redirect,
        credential_status=credential_status,
        credential_key_hint=credential_key_hint if credential_status == "active" else None,
        complete=complete,
        updated_at=config.updated_at,
    )
