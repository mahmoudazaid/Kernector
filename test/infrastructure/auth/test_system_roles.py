"""System admin roles and atomic last-admin guard (#456)."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from infrastructure.auth.errors import (
    DisabledUserError,
    LastSystemAdminError,
    UserNotFoundError,
)
from infrastructure.auth.sql_store import SqlAuthStore


def _store(tmp_path: Path) -> SqlAuthStore:
    return SqlAuthStore(tmp_path / "auth.sqlite")


def test_bootstrap_grants_first_system_admin_when_none_enabled(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    assert store.count_enabled_system_admins() == 0
    role = store.grant_system_admin(alice.user_id)
    assert role.user_id == alice.user_id
    assert role.role == "system_admin"
    assert role.status == "active"
    assert store.count_enabled_system_admins() == 1
    assert store.list_system_roles(alice.user_id) == (role,)


def test_bootstrap_rejects_disabled_user(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    store.disable_user(alice.user_id)
    with pytest.raises(DisabledUserError):
        store.grant_system_admin(alice.user_id)
    assert store.count_enabled_system_admins() == 0


def test_grant_system_admin_unknown_user_raises(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(UserNotFoundError):
        store.grant_system_admin("usr_missing")


def test_second_admin_grant_succeeds_when_one_enabled_exists(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    bob = store.create_user("bob", "secret-b")
    store.grant_system_admin(alice.user_id)
    store.grant_system_admin(bob.user_id)
    assert store.count_enabled_system_admins() == 2


def test_revoke_non_last_admin_succeeds(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    bob = store.create_user("bob", "secret-b")
    store.grant_system_admin(alice.user_id)
    store.grant_system_admin(bob.user_id)
    assert store.revoke_system_admin(bob.user_id) is True
    assert store.count_enabled_system_admins() == 1
    remaining = store.get_system_role(alice.user_id)
    assert remaining is not None
    assert remaining.status == "active"


def test_revoke_last_enabled_admin_fails_atomically(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    store.grant_system_admin(alice.user_id)
    with pytest.raises(LastSystemAdminError):
        store.revoke_system_admin(alice.user_id)
    role = store.get_system_role(alice.user_id)
    assert role is not None
    assert role.status == "active"
    assert store.count_enabled_system_admins() == 1


def test_disable_last_enabled_admin_fails_atomically(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    store.grant_system_admin(alice.user_id)
    with pytest.raises(LastSystemAdminError):
        store.disable_system_admin(alice.user_id)
    assert store.count_enabled_system_admins() == 1


def test_disabled_admin_row_does_not_satisfy_last_admin_guard(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    bob = store.create_user("bob", "secret-b")
    store.grant_system_admin(alice.user_id)
    store.grant_system_admin(bob.user_id)
    assert store.disable_system_admin(bob.user_id) is True
    assert store.count_enabled_system_admins() == 1
    bob_role = store.get_system_role(bob.user_id)
    assert bob_role is not None
    assert bob_role.status == "disabled"
    with pytest.raises(LastSystemAdminError):
        store.revoke_system_admin(alice.user_id)
    assert store.count_enabled_system_admins() == 1


def test_disable_user_of_last_admin_fails(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    store.grant_system_admin(alice.user_id)
    with pytest.raises(LastSystemAdminError):
        store.disable_user(alice.user_id)
    user = store.get_user(alice.user_id)
    assert user is not None
    assert user.status == "active"
    assert store.count_enabled_system_admins() == 1


def test_delete_user_of_last_admin_fails(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    store.grant_system_admin(alice.user_id)
    with pytest.raises(LastSystemAdminError):
        store.delete_user(alice.user_id)
    assert store.get_user(alice.user_id) is not None
    assert store.count_enabled_system_admins() == 1


def test_delete_non_last_admin_user_succeeds(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    bob = store.create_user("bob", "secret-b")
    store.grant_system_admin(alice.user_id)
    store.grant_system_admin(bob.user_id)
    store.delete_user(bob.user_id)
    assert store.get_user(bob.user_id) is None
    assert store.count_enabled_system_admins() == 1


def test_concurrent_demotion_of_last_two_admins_one_succeeds(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    bob = store.create_user("bob", "secret-b")
    store.grant_system_admin(alice.user_id)
    store.grant_system_admin(bob.user_id)

    results: list[str] = []
    barrier = threading.Barrier(2)

    def demote(user_id: str) -> None:
        barrier.wait(timeout=5)
        try:
            store.revoke_system_admin(user_id)
            results.append("ok")
        except LastSystemAdminError:
            results.append("blocked")

    t1 = threading.Thread(target=demote, args=(alice.user_id,))
    t2 = threading.Thread(target=demote, args=(bob.user_id,))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)
    assert sorted(results) == ["blocked", "ok"]
    assert store.count_enabled_system_admins() == 1


def test_disabled_user_does_not_count_as_enabled_admin(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alice = store.create_user("alice", "secret-a")
    bob = store.create_user("bob", "secret-b")
    store.grant_system_admin(alice.user_id)
    store.grant_system_admin(bob.user_id)
    store.disable_user(bob.user_id)
    assert store.count_enabled_system_admins() == 1
    bob_user = store.get_user(bob.user_id)
    assert bob_user is not None
    assert bob_user.status == "disabled"
