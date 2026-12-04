"""Admin local-user lifecycle use cases with ordered cross-store cutoff (#454)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from application.errors import InputRejectedError
from domain.auth.models import StoredUser, UserStatus
from domain.auth.password_policy import validate_password
from domain.mcp_access.ports import McpAccessCatalogStore

_USERNAME_MAX_LEN = 64


def _require_username(username: str) -> str:
    cleaned = username.strip()
    if not cleaned:
        raise InputRejectedError("username is required")
    if len(cleaned) > _USERNAME_MAX_LEN:
        raise InputRejectedError(
            f"username must be at most {_USERNAME_MAX_LEN} characters"
        )
    return cleaned


class UserAdminNotFoundError(LookupError):
    """Target user does not exist."""


class CannotDisableSelfError(PermissionError):
    """An admin cannot disable their own account."""


class UsernameTakenError(ValueError):
    """Create rejected because the username is already in use."""


class LastSystemAdminProtectedError(PermissionError):
    """Disable rejected because the target is the last enabled System Admin."""


@dataclass(frozen=True, slots=True)
class UserSummary:
    """Secret-free user projection for admin APIs."""

    user_id: str
    username: str
    status: UserStatus
    created_at: str
    updated_at: str


def _summary(user: StoredUser) -> UserSummary:
    return UserSummary(
        user_id=user.user_id,
        username=user.username,
        status=user.status,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


class UserAdminAuthStore(Protocol):
    """AuthStore subset required by user-admin use cases."""

    def create_user(self, username: str, password: str) -> StoredUser: ...

    def get_user(self, user_id: str) -> StoredUser | None: ...

    def list_users(self) -> tuple[StoredUser, ...]: ...

    def disable_user_and_revoke_sessions(self, user_id: str) -> bool: ...

    def enable_user(self, user_id: str) -> bool: ...

    def set_password_and_revoke_sessions(self, user_id: str, password: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class CreateUser:
    """Create a local user without grants or membership."""

    auth: UserAdminAuthStore
    mcp: McpAccessCatalogStore

    def execute(self, username: str, password: str) -> UserSummary:
        cleaned = _require_username(username)
        validate_password(password)
        user = self.auth.create_user(cleaned, password)
        return _summary(user)


@dataclass(frozen=True, slots=True)
class ListUsers:
    """List local users (secret-free)."""

    auth: UserAdminAuthStore

    def execute(self) -> tuple[UserSummary, ...]:
        return tuple(_summary(user) for user in self.auth.list_users())


@dataclass(frozen=True, slots=True)
class DisableUser:
    """Disable a user: AuthStore cutoff first, then idempotent MCP cleanup."""

    auth: UserAdminAuthStore
    mcp: McpAccessCatalogStore

    def execute(self, user_id: str, *, actor_user_id: str) -> UserSummary:
        if user_id == actor_user_id:
            raise CannotDisableSelfError("cannot disable your own account")
        existing = self.auth.get_user(user_id)
        if existing is None:
            raise UserAdminNotFoundError("unknown user")
        if not self.auth.disable_user_and_revoke_sessions(user_id):
            raise UserAdminNotFoundError("unknown user")
        # Auth cutoff committed — user is denied. MCP cleanup is best-effort
        # but must succeed for this call; failures are retryable/idempotent.
        self.mcp.revoke_all_for_user(user_id)
        user = self.auth.get_user(user_id)
        assert user is not None
        return _summary(user)


@dataclass(frozen=True, slots=True)
class ReactivateUser:
    """Re-enable a disabled user without restoring sessions or MCP profiles."""

    auth: UserAdminAuthStore
    mcp: McpAccessCatalogStore

    def execute(self, user_id: str) -> UserSummary:
        existing = self.auth.get_user(user_id)
        if existing is None:
            raise UserAdminNotFoundError("unknown user")
        if not self.auth.enable_user(user_id):
            raise UserAdminNotFoundError("unknown user")
        user = self.auth.get_user(user_id)
        assert user is not None
        return _summary(user)


@dataclass(frozen=True, slots=True)
class ResetUserPassword:
    """Reset password: MCP revoke first, then atomic password + session cutoff."""

    auth: UserAdminAuthStore
    mcp: McpAccessCatalogStore

    def execute(self, user_id: str, password: str) -> UserSummary:
        existing = self.auth.get_user(user_id)
        if existing is None:
            raise UserAdminNotFoundError("unknown user")
        validate_password(password)
        # MCP first so a later auth failure never leaves old password+MCP both live.
        self.mcp.revoke_all_for_user(user_id)
        if not self.auth.set_password_and_revoke_sessions(user_id, password):
            raise UserAdminNotFoundError("unknown user")
        user = self.auth.get_user(user_id)
        assert user is not None
        return _summary(user)
