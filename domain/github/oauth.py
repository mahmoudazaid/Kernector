"""Domain contracts for workspace-scoped GitHub OAuth grants and CSRF state."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from domain.errors import DomainValidationError

_MAX_TEXT = 512
_REDACTED = "***"


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise DomainValidationError(
            f"{field_name} must be a string, got {type(value).__name__}"
        )
    text = value.strip()
    if not text:
        raise DomainValidationError(f"{field_name} must be non-empty")
    if len(text) > _MAX_TEXT:
        raise DomainValidationError(
            f"{field_name} must be at most {_MAX_TEXT} characters"
        )
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise DomainValidationError(f"{field_name} must not contain control characters")
    return text


class ConnectionStoreDelete:
    """Mutator result that deletes the grant for the targeted workspace."""


DELETE_GRANT = ConnectionStoreDelete()


@dataclass(frozen=True, slots=True)
class GitHubOAuthConnection:
    """Persisted GitHub grant plus selection/sync metadata (no secrets in repr).

    Workspace identity is a store method key, not a DTO field.
    """

    access_token: str
    refresh_token: str | None
    account_login: str | None
    owner: str | None
    repo: str | None
    project_owner: str | None
    project_number: int | None
    last_synced_at: str | None
    last_sync_new: int | None
    last_sync_updated: int | None
    last_sync_unchanged: int | None
    last_sync_removed: int | None
    last_sync_failed: int | None
    reauthorization_required: bool
    connector_id: str | None = None
    repositories: tuple[Mapping[str, object], ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.access_token, "access_token")
        if self.refresh_token is not None:
            _require_text(self.refresh_token, "refresh_token")
        if self.account_login is not None:
            _require_text(self.account_login, "account_login")
        if self.owner is not None:
            _require_text(self.owner, "owner")
        if self.repo is not None:
            _require_text(self.repo, "repo")
        if self.project_owner is not None:
            _require_text(self.project_owner, "project_owner")
        if self.project_number is not None and (
            not isinstance(self.project_number, int)
            or isinstance(self.project_number, bool)
            or self.project_number < 1
        ):
            raise DomainValidationError("project_number must be a positive integer")
        if not isinstance(self.reauthorization_required, bool):
            raise DomainValidationError("reauthorization_required must be a bool")
        if self.connector_id is not None:
            _require_text(self.connector_id, "connector_id")
        if not isinstance(self.repositories, tuple):
            raise DomainValidationError("repositories must be a tuple of mappings")

    def __repr__(self) -> str:
        return (
            "GitHubOAuthConnection("
            f"access_token={_REDACTED!r}, refresh_token={_REDACTED!r}, "
            f"account_login={self.account_login!r}, owner={self.owner!r}, "
            f"repo={self.repo!r}, project_owner={self.project_owner!r}, "
            f"project_number={self.project_number!r}, "
            f"connector_id={self.connector_id!r}, "
            f"repositories={len(self.repositories)}, "
            f"last_synced_at={self.last_synced_at!r}, "
            f"reauthorization_required={self.reauthorization_required})"
        )


@dataclass(frozen=True, slots=True)
class GitHubOAuthStateBinding:
    """Single-use OAuth state bound to trusted user and workspace identity."""

    token: str
    user_id: str
    workspace_id: str
    expires_at: float

    def __post_init__(self) -> None:
        _require_text(self.token, "token")
        _require_text(self.user_id, "user_id")
        _require_text(self.workspace_id, "workspace_id")
        if not isinstance(self.expires_at, (int, float)) or self.expires_at <= 0:
            raise DomainValidationError("expires_at must be a positive number")
