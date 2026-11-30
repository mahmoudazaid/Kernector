"""Domain contracts for workspace-scoped Jira Cloud OAuth grants and CSRF state."""

from __future__ import annotations

from dataclasses import dataclass

from domain.errors import DomainValidationError

_MAX_TEXT = 512
_MAX_SECRET = 8192
_REDACTED = "***"


def _require_text(value: object, field_name: str, *, max_length: int = _MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise DomainValidationError(
            f"{field_name} must be a string, got {type(value).__name__}"
        )
    text = value.strip()
    if not text:
        raise DomainValidationError(f"{field_name} must be non-empty")
    if len(text) > max_length:
        raise DomainValidationError(
            f"{field_name} must be at most {max_length} characters"
        )
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise DomainValidationError(f"{field_name} must not contain control characters")
    return text


def _require_secret(value: object, field_name: str) -> str:
    """Validate OAuth tokens; Atlassian JWTs exceed the normal text cap."""
    return _require_text(value, field_name, max_length=_MAX_SECRET)


class ConnectionStoreDelete:
    """Mutator result that deletes the grant for the targeted workspace."""


DELETE_GRANT = ConnectionStoreDelete()


@dataclass(frozen=True, slots=True)
class JiraOAuthSite:
    """Selected Atlassian Cloud site stored on the grant."""

    cloud_id: str
    site_url: str
    name: str

    def __post_init__(self) -> None:
        _require_text(self.cloud_id, "cloud_id")
        _require_text(self.site_url, "site_url")
        _require_text(self.name, "name")

    @property
    def instance_id(self) -> str:
        return self.cloud_id

    def browse_url(self, issue_key: str) -> str:
        return f"{self.site_url}/browse/{issue_key}"


@dataclass(frozen=True, slots=True)
class JiraOAuthConnection:
    """Persisted Atlassian grant plus selected site/projects (no secrets in repr).

    Workspace identity is a store method key, not a DTO field. Tokens may be
    ``None`` after a rejected refresh so the consumed refresh token is never
    kept; the row remains for status and disconnect-purge.
    """

    access_token: str | None
    refresh_token: str | None
    access_token_expires_at: float | None = None
    account_name: str | None = None
    site: JiraOAuthSite | None = None
    project_keys: tuple[str, ...] = ()
    last_synced_at: str | None = None
    last_sync_new: int | None = None
    last_sync_updated: int | None = None
    last_sync_unchanged: int | None = None
    last_sync_removed: int | None = None
    last_sync_failed: int | None = None
    reauthorization_required: bool = False
    connector_id: str | None = None

    def __post_init__(self) -> None:
        if self.access_token is not None:
            _require_secret(self.access_token, "access_token")
        if self.refresh_token is not None:
            _require_secret(self.refresh_token, "refresh_token")
        if self.account_name is not None:
            _require_text(self.account_name, "account_name")
        if self.site is not None and not isinstance(self.site, JiraOAuthSite):
            raise DomainValidationError("site must be a JiraOAuthSite")
        if not isinstance(self.project_keys, tuple):
            raise DomainValidationError("project_keys must be a tuple of strings")
        for key in self.project_keys:
            _require_text(key, "project_keys item")
        if not isinstance(self.reauthorization_required, bool):
            raise DomainValidationError("reauthorization_required must be a bool")
        if self.connector_id is not None:
            _require_text(self.connector_id, "connector_id")
        if self.access_token_expires_at is not None and (
            not isinstance(self.access_token_expires_at, (int, float))
            or isinstance(self.access_token_expires_at, bool)
        ):
            raise DomainValidationError("access_token_expires_at must be a number")

    def __repr__(self) -> str:
        return (
            "JiraOAuthConnection("
            f"access_token='{_REDACTED}', refresh_token='{_REDACTED}', "
            f"account_name={self.account_name}, site={self.site}, "
            f"project_keys={self.project_keys}, "
            f"connector_id={self.connector_id}, "
            f"last_synced_at={self.last_synced_at}, "
            f"reauthorization_required={self.reauthorization_required})"
        )


@dataclass(frozen=True, slots=True)
class JiraOAuthStateBinding:
    """Single-use OAuth state bound to trusted user, workspace, and flow nonce."""

    nonce: str
    user_id: str
    workspace_id: str
    expires_at: float

    def __post_init__(self) -> None:
        _require_text(self.nonce, "nonce")
        _require_text(self.user_id, "user_id")
        _require_text(self.workspace_id, "workspace_id")
        if not isinstance(self.expires_at, (int, float)) or self.expires_at <= 0:
            raise DomainValidationError("expires_at must be a positive number")
