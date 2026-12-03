"""User-admin use cases: ordered cutoff + failure injection (#454)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from application.auth.user_admin import (
    CannotDisableSelfError,
    CreateUser,
    DisableUser,
    ListUsers,
    ReactivateUser,
    ResetUserPassword,
    UserAdminNotFoundError,
    UserSummary,
)
from domain.auth.models import StoredUser
from domain.auth.password_policy import PasswordPolicyError
from infrastructure.auth.errors import LastSystemAdminError


def _user(
    user_id: str,
    username: str,
    *,
    status: str = "active",
) -> StoredUser:
    now = datetime.now(UTC).isoformat()
    return StoredUser(
        user_id=user_id,
        username=username,
        password_hash="hash",
        created_at=now,
        updated_at=now,
        status=status,  # type: ignore[arg-type]
    )


@dataclass
class FakeAuthStore:
    users: dict[str, StoredUser] = field(default_factory=dict)
    sessions_revoked: set[str] = field(default_factory=set)
    passwords: dict[str, str] = field(default_factory=dict)
    last_admin_ids: set[str] = field(default_factory=set)
    fail_set_password: bool = False

    def create_user(self, username: str, password: str) -> StoredUser:
        from domain.auth.password_policy import validate_password
        from domain.auth.principal import new_user_id

        validate_password(password)
        user_id = new_user_id()
        user = _user(user_id, username.strip())
        self.users[user_id] = user
        self.passwords[user_id] = password
        return user

    def get_user(self, user_id: str) -> StoredUser | None:
        return self.users.get(user_id)

    def list_users(self) -> tuple[StoredUser, ...]:
        return tuple(
            sorted(self.users.values(), key=lambda u: u.username.lower())
        )

    def disable_user_and_revoke_sessions(self, user_id: str) -> bool:
        user = self.users.get(user_id)
        if user is None:
            return False
        if user.status != "disabled" and user_id in self.last_admin_ids:
            raise LastSystemAdminError("last admin")
        now = datetime.now(UTC).isoformat()
        self.users[user_id] = StoredUser(
            user_id=user.user_id,
            username=user.username,
            password_hash=user.password_hash,
            created_at=user.created_at,
            updated_at=now,
            status="disabled",
        )
        self.sessions_revoked.add(user_id)
        return True

    def enable_user(self, user_id: str) -> bool:
        user = self.users.get(user_id)
        if user is None:
            return False
        now = datetime.now(UTC).isoformat()
        self.users[user_id] = StoredUser(
            user_id=user.user_id,
            username=user.username,
            password_hash=user.password_hash,
            created_at=user.created_at,
            updated_at=now,
            status="active",
        )
        return True

    def set_password_and_revoke_sessions(self, user_id: str, password: str) -> bool:
        from domain.auth.password_policy import validate_password

        validate_password(password)
        if self.fail_set_password:
            raise RuntimeError("auth set_password failed")
        user = self.users.get(user_id)
        if user is None:
            return False
        self.passwords[user_id] = password
        self.sessions_revoked.add(user_id)
        return True


@dataclass
class FakeMcpCatalog:
    revoked_calls: list[str] = field(default_factory=list)
    fail_once: bool = False
    _failed: bool = False

    def revoke_all_for_user(self, user_id: str) -> int:
        if self.fail_once and not self._failed:
            self._failed = True
            raise RuntimeError("mcp cleanup failed")
        self.revoked_calls.append(user_id)
        return 1


def test_create_user_returns_secret_free_summary() -> None:
    auth = FakeAuthStore()
    mcp = FakeMcpCatalog()
    created = CreateUser(auth=auth, mcp=mcp).execute("alice", "secret-password")
    assert isinstance(created, UserSummary)
    assert created.username == "alice"
    assert created.status == "active"
    assert not hasattr(created, "password_hash")
    assert "password" not in created.__dataclass_fields__
    assert mcp.revoked_calls == []


def test_create_user_rejects_empty_password() -> None:
    auth = FakeAuthStore()
    with pytest.raises(PasswordPolicyError, match="required"):
        CreateUser(auth=auth, mcp=FakeMcpCatalog()).execute("alice", "")


def test_list_users_secret_free_and_ordered() -> None:
    auth = FakeAuthStore()
    CreateUser(auth=auth, mcp=FakeMcpCatalog()).execute("bob", "secret-password")
    CreateUser(auth=auth, mcp=FakeMcpCatalog()).execute("alice", "secret-password")
    listed = ListUsers(auth=auth).execute()
    assert [u.username for u in listed] == ["alice", "bob"]
    assert all("password" not in u.__dataclass_fields__ for u in listed)


def test_disable_auth_cutoff_then_mcp_cleanup() -> None:
    auth = FakeAuthStore()
    mcp = FakeMcpCatalog()
    user = auth.create_user("alice", "secret-password")
    actor = auth.create_user("admin", "secret-password")
    DisableUser(auth=auth, mcp=mcp).execute(
        user.user_id, actor_user_id=actor.user_id
    )
    assert auth.get_user(user.user_id).status == "disabled"
    assert user.user_id in auth.sessions_revoked
    assert mcp.revoked_calls == [user.user_id]


def test_disable_mcp_failure_after_auth_leaves_user_denied_retryable() -> None:
    auth = FakeAuthStore()
    mcp = FakeMcpCatalog(fail_once=True)
    user = auth.create_user("alice", "secret-password")
    actor = auth.create_user("admin", "secret-password")
    with pytest.raises(RuntimeError, match="mcp cleanup failed"):
        DisableUser(auth=auth, mcp=mcp).execute(
            user.user_id, actor_user_id=actor.user_id
        )
    assert auth.get_user(user.user_id).status == "disabled"
    assert user.user_id in auth.sessions_revoked
    assert mcp.revoked_calls == []

    # Retry succeeds and cleans MCP
    DisableUser(auth=auth, mcp=mcp).execute(
        user.user_id, actor_user_id=actor.user_id
    )
    assert mcp.revoked_calls == [user.user_id]


def test_disable_self_rejected() -> None:
    auth = FakeAuthStore()
    user = auth.create_user("alice", "secret-password")
    with pytest.raises(CannotDisableSelfError):
        DisableUser(auth=auth, mcp=FakeMcpCatalog()).execute(
            user.user_id, actor_user_id=user.user_id
        )
    assert auth.get_user(user.user_id).status == "active"


def test_disable_last_admin_denied_no_mcp() -> None:
    auth = FakeAuthStore()
    mcp = FakeMcpCatalog()
    admin = auth.create_user("admin", "secret-password")
    auth.last_admin_ids.add(admin.user_id)
    actor = auth.create_user("other", "secret-password")
    with pytest.raises(LastSystemAdminError):
        DisableUser(auth=auth, mcp=mcp).execute(
            admin.user_id, actor_user_id=actor.user_id
        )
    assert mcp.revoked_calls == []
    assert auth.get_user(admin.user_id).status == "active"


def test_disable_unknown_user() -> None:
    auth = FakeAuthStore()
    actor = auth.create_user("admin", "secret-password")
    with pytest.raises(UserAdminNotFoundError):
        DisableUser(auth=auth, mcp=FakeMcpCatalog()).execute(
            "usr_missing", actor_user_id=actor.user_id
        )


def test_password_reset_mcp_first_then_auth() -> None:
    auth = FakeAuthStore()
    mcp = FakeMcpCatalog()
    user = auth.create_user("alice", "old-password-long")
    order: list[str] = []

    class OrderedMcp(FakeMcpCatalog):
        def revoke_all_for_user(self, user_id: str) -> int:
            order.append("mcp")
            return super().revoke_all_for_user(user_id)

    class OrderedAuth(FakeAuthStore):
        def set_password_and_revoke_sessions(
            self, user_id: str, password: str
        ) -> bool:
            order.append("auth")
            return super().set_password_and_revoke_sessions(user_id, password)

    ordered_auth = OrderedAuth(
        users=auth.users, passwords=auth.passwords
    )
    ordered_mcp = OrderedMcp()
    ResetUserPassword(auth=ordered_auth, mcp=ordered_mcp).execute(
        user.user_id, "new-password-long"
    )
    assert order == ["mcp", "auth"]
    assert ordered_auth.passwords[user.user_id] == "new-password-long"
    assert user.user_id in ordered_auth.sessions_revoked


def test_password_reset_auth_failure_after_mcp_leaves_password_unchanged() -> None:
    auth = FakeAuthStore(fail_set_password=True)
    mcp = FakeMcpCatalog()
    user = auth.create_user("alice", "old-password-long")
    with pytest.raises(RuntimeError, match="auth set_password failed"):
        ResetUserPassword(auth=auth, mcp=mcp).execute(
            user.user_id, "new-password-long"
        )
    assert auth.passwords[user.user_id] == "old-password-long"
    assert mcp.revoked_calls == [user.user_id]


def test_password_reset_mcp_failure_denies_without_password_change() -> None:
    auth = FakeAuthStore()
    mcp = FakeMcpCatalog(fail_once=True)
    user = auth.create_user("alice", "old-password-long")
    with pytest.raises(RuntimeError, match="mcp cleanup failed"):
        ResetUserPassword(auth=auth, mcp=mcp).execute(
            user.user_id, "new-password-long"
        )
    assert auth.passwords[user.user_id] == "old-password-long"
    assert user.user_id not in auth.sessions_revoked


def test_reactivate_does_not_restore_sessions_or_mcp() -> None:
    auth = FakeAuthStore()
    mcp = FakeMcpCatalog()
    user = auth.create_user("alice", "secret-password")
    actor = auth.create_user("admin", "secret-password")
    DisableUser(auth=auth, mcp=mcp).execute(
        user.user_id, actor_user_id=actor.user_id
    )
    mcp.revoked_calls.clear()
    auth.sessions_revoked.clear()

    result = ReactivateUser(auth=auth, mcp=mcp).execute(user.user_id)
    assert result.status == "active"
    assert auth.get_user(user.user_id).status == "active"
    assert mcp.revoked_calls == []
    assert auth.sessions_revoked == set()
