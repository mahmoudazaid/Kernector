"""Composition rules for System Admin bootstrap and grants (#456)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.errors import ConfigurationError
from composition.auth.system_admin import (
    bootstrap_or_grant_system_admin,
    revoke_system_admin_for_username,
)
from infrastructure.auth.sql_store import SqlAuthStore


def test_bootstrap_grants_when_zero_enabled_admins(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    store.create_user("alice", "secret-a")
    role = bootstrap_or_grant_system_admin(
        "alice", actor_username=None, auth_store=store
    )
    assert role.role == "system_admin"
    assert role.status == "active"


def test_bootstrap_rejects_when_enabled_admin_exists(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    store.create_user("alice", "secret-a")
    store.create_user("bob", "secret-b")
    bootstrap_or_grant_system_admin("alice", actor_username=None, auth_store=store)
    with pytest.raises(ConfigurationError, match="already exists"):
        bootstrap_or_grant_system_admin(
            "bob", actor_username=None, auth_store=store
        )


def test_second_admin_requires_enabled_system_admin_actor(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    store.create_user("alice", "secret-a")
    store.create_user("bob", "secret-b")
    store.create_user("carol", "secret-c")
    bootstrap_or_grant_system_admin("alice", actor_username=None, auth_store=store)
    with pytest.raises(ConfigurationError, match="System Admin"):
        bootstrap_or_grant_system_admin(
            "bob", actor_username="carol", auth_store=store
        )
    role = bootstrap_or_grant_system_admin(
        "bob", actor_username="alice", auth_store=store
    )
    assert role.status == "active"
    assert store.count_enabled_system_admins() == 2


def test_bootstrap_rejects_disabled_username(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    alice = store.create_user("alice", "secret-a")
    store.disable_user(alice.user_id)
    with pytest.raises(ConfigurationError, match="disabled"):
        bootstrap_or_grant_system_admin(
            "alice", actor_username=None, auth_store=store
        )


def test_revoke_last_admin_surfaces_configuration_error(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    store.create_user("alice", "secret-a")
    bootstrap_or_grant_system_admin("alice", actor_username=None, auth_store=store)
    with pytest.raises(ConfigurationError, match="final enabled"):
        revoke_system_admin_for_username("alice", auth_store=store)
