"""Atomic AuthStore cutoff ops for admin user lifecycle (#454)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from infrastructure.auth.errors import LastSystemAdminError, UserNotFoundError
from infrastructure.auth.sql_store import SqlAuthStore


def _store(tmp_path: Path) -> SqlAuthStore:
    return SqlAuthStore(tmp_path / "auth.sqlite")


def test_disable_user_and_revoke_sessions_disables_and_cuts_sessions(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-password")
    bob = store.create_user("bob", "secret-password")
    store.grant_system_admin(alice.user_id)
    store.grant_system_admin(bob.user_id)
    now = datetime(2026, 3, 1, tzinfo=UTC)
    sid, _ = store.create_session(bob.user_id, ttl_seconds=3600, now=now)
    assert store.get_session(sid, now=now) is not None

    assert store.disable_user_and_revoke_sessions(bob.user_id) is True

    user = store.get_user(bob.user_id)
    assert user is not None
    assert user.status == "disabled"
    assert store.get_session(sid, now=now) is None
    assert store.count_enabled_system_admins() == 1


def test_disable_user_and_revoke_sessions_idempotent_when_already_disabled(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-password")
    bob = store.create_user("bob", "secret-password")
    store.grant_system_admin(alice.user_id)
    store.disable_user(bob.user_id)
    assert store.disable_user_and_revoke_sessions(bob.user_id) is True
    user = store.get_user(bob.user_id)
    assert user is not None
    assert user.status == "disabled"


def test_disable_user_and_revoke_sessions_rejects_last_admin_same_txn(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-password")
    store.grant_system_admin(alice.user_id)
    now = datetime(2026, 3, 1, tzinfo=UTC)
    sid, _ = store.create_session(alice.user_id, ttl_seconds=3600, now=now)

    with pytest.raises(LastSystemAdminError):
        store.disable_user_and_revoke_sessions(alice.user_id)

    user = store.get_user(alice.user_id)
    assert user is not None
    assert user.status == "active"
    assert store.get_session(sid, now=now) is not None
    assert store.count_enabled_system_admins() == 1


def test_set_password_and_revoke_sessions_updates_hash_and_cuts_sessions(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "old-password")
    now = datetime(2026, 3, 1, tzinfo=UTC)
    sid, _ = store.create_session(alice.user_id, ttl_seconds=3600, now=now)

    assert store.set_password_and_revoke_sessions(alice.user_id, "new-password")

    assert store.authenticate("alice", "old-password") is None
    assert store.authenticate("alice", "new-password") is not None
    assert store.get_session(sid, now=now) is None


def test_set_password_and_revoke_sessions_unknown_user_raises(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    with pytest.raises(UserNotFoundError):
        store.set_password_and_revoke_sessions("usr_missing", "new-password")


def test_set_password_and_revoke_sessions_rejects_empty_password(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "old-password")
    with pytest.raises(Exception, match="required"):
        store.set_password_and_revoke_sessions(alice.user_id, "")
    assert store.authenticate("alice", "old-password") is not None


def test_enable_user_reactivates_without_restoring_sessions(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-password")
    bob = store.create_user("bob", "secret-password")
    store.grant_system_admin(alice.user_id)
    now = datetime(2026, 3, 1, tzinfo=UTC)
    sid, _ = store.create_session(bob.user_id, ttl_seconds=3600, now=now)
    store.disable_user_and_revoke_sessions(bob.user_id)

    assert store.enable_user(bob.user_id) is True

    user = store.get_user(bob.user_id)
    assert user is not None
    assert user.status == "active"
    assert store.get_session(sid, now=now) is None
