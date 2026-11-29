"""Domain contracts for company-managed Google Drive OAuth and workspace selection."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from domain.errors import DomainValidationError

_MAX_TEXT = 512
_MAX_TOKEN = 128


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


def _require_token(value: object, field_name: str) -> str:
    token = _require_text(value, field_name)
    if len(token) > _MAX_TOKEN:
        raise DomainValidationError(
            f"{field_name} must be at most {_MAX_TOKEN} characters"
        )
    return token


def _require_non_negative_int(value: object, field_name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise DomainValidationError(f"{field_name} must be a non-negative integer")
    return value


def new_drive_connection_id() -> str:
    """Return a fresh opaque Drive OAuth connection identifier."""
    return f"gdc_{uuid.uuid4().hex}"


@dataclass(frozen=True, slots=True)
class DriveSelectionItem:
    """One selected Drive folder or file."""

    id: str
    name: str

    def __post_init__(self) -> None:
        _require_text(self.id, "id")
        _require_text(self.name, "name")


@dataclass(frozen=True, slots=True)
class DriveSyncSnapshot:
    """Per-workspace sync summary for one Drive selection."""

    synced_at: str
    new_count: int
    updated_count: int
    unchanged_count: int
    failed_count: int

    def __post_init__(self) -> None:
        _require_text(self.synced_at, "synced_at")
        _require_non_negative_int(self.new_count, "new_count")
        _require_non_negative_int(self.updated_count, "updated_count")
        _require_non_negative_int(self.unchanged_count, "unchanged_count")
        _require_non_negative_int(self.failed_count, "failed_count")


@dataclass(frozen=True, slots=True)
class DriveOAuthConnection:
    """Company/deployment-owned Drive OAuth credential and account metadata."""

    connection_id: str
    refresh_token: str
    access_token: str | None
    account_email: str | None
    account_email_unverified: bool = False
    granted_scopes: frozenset[str] = frozenset()
    reauthorization_required: bool = False

    def __post_init__(self) -> None:
        _require_token(self.connection_id, "connection_id")
        _require_text(self.refresh_token, "refresh_token")
        if self.access_token is not None:
            _require_text(self.access_token, "access_token")
        if self.account_email is not None:
            _require_text(self.account_email, "account_email")
        if not isinstance(self.account_email_unverified, bool):
            raise DomainValidationError("account_email_unverified must be a bool")
        if not isinstance(self.granted_scopes, frozenset) or not all(
            isinstance(scope, str) and scope.strip() for scope in self.granted_scopes
        ):
            raise DomainValidationError(
                "granted_scopes must be a frozenset of non-empty strings"
            )
        if not isinstance(self.reauthorization_required, bool):
            raise DomainValidationError("reauthorization_required must be a bool")

    def __repr__(self) -> str:
        return (
            "DriveOAuthConnection("
            f"connection_id={self.connection_id!r}, refresh_token='***', "
            f"access_token='***', account_email={self.account_email!r}, "
            f"account_email_unverified={self.account_email_unverified}, "
            f"granted_scopes={len(self.granted_scopes)}, "
            f"reauthorization_required={self.reauthorization_required})"
        )


@dataclass(frozen=True, slots=True)
class WorkspaceDriveSelection:
    """Workspace-owned Drive selection/access for one shared connection."""

    connection_id: str
    folders: tuple[DriveSelectionItem, ...] = ()
    files: tuple[DriveSelectionItem, ...] = ()
    last_sync: DriveSyncSnapshot | None = None

    def __post_init__(self) -> None:
        _require_token(self.connection_id, "connection_id")
        if not isinstance(self.folders, tuple) or not all(
            isinstance(item, DriveSelectionItem) for item in self.folders
        ):
            raise DomainValidationError("folders must be a tuple of DriveSelectionItem")
        if not isinstance(self.files, tuple) or not all(
            isinstance(item, DriveSelectionItem) for item in self.files
        ):
            raise DomainValidationError("files must be a tuple of DriveSelectionItem")
        if self.last_sync is not None and not isinstance(self.last_sync, DriveSyncSnapshot):
            raise DomainValidationError("last_sync must be a DriveSyncSnapshot")


@dataclass(frozen=True, slots=True)
class DriveOAuthStateBinding:
    """Single-use OAuth state bound to trusted identity and management context."""

    token: str
    user_id: str
    connection_id: str
    management_context: str
    expires_at: float

    def __post_init__(self) -> None:
        _require_token(self.token, "token")
        _require_token(self.user_id, "user_id")
        _require_token(self.connection_id, "connection_id")
        _require_token(self.management_context, "management_context")
        if not isinstance(self.expires_at, (int, float)) or self.expires_at <= 0:
            raise DomainValidationError("expires_at must be a positive number")
