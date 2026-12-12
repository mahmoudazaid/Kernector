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


def test_delegated_users_manage_without_system_admin_cannot_grant(
    tmp_path: Path,
) -> None:
    """#509: system.users.manage alone cannot grant protected system_admin."""
    from application.auth.rbac_mutations import RbacMutations
    from composition.auth.authorization import build_authorization_policy
    from domain.auth.authorization import AssignmentScope

    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("alice", "secret-a")
    operator = store.create_user("operator", "secret-b")
    store.create_user("target", "secret-c")
    bootstrap_or_grant_system_admin("alice", actor_username=None, auth_store=store)
    uc = RbacMutations(
        open_uow=store.rbac_unit_of_work,
        open_read_uow=store.rbac_read_session,
        policy=build_authorization_policy(),
    )
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=operator.user_id,
        permission="system.users.manage",
        scope=AssignmentScope.system(),
    )
    assert store.get_system_role(operator.user_id) is None

    with pytest.raises(ConfigurationError, match="System Admin"):
        bootstrap_or_grant_system_admin(
            "target", actor_username="operator", auth_store=store
        )
    assert store.get_system_role(store.get_user_by_username("target").user_id) is None
    assert store.count_enabled_system_admins() == 1
