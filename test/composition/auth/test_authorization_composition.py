"""Composition RoleAssignments loader and authorization policy (#456)."""

from __future__ import annotations

from pathlib import Path

from composition.auth.authorization import (
    build_authorization_policy,
    load_role_assignments,
)
from domain.auth.authorization import AuthScope
from infrastructure.auth.sql_store import SqlAuthStore


def test_load_role_assignments_binds_active_memberships_by_workspace(
    tmp_path: Path,
) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    alice = store.create_user("alice", "secret-a")
    store.grant_system_admin(alice.user_id)
    store.grant_membership(alice.user_id, "ws_a", role="workspace_admin")
    store.grant_membership(alice.user_id, "ws_b", role="viewer")
    store.grant_membership(alice.user_id, "ws_c", role="member")
    store.disable_membership(alice.user_id, "ws_c")

    assignments = load_role_assignments(store, alice.user_id)
    assert assignments.system_roles == ("system_admin",)
    assert dict(assignments.workspace_roles) == {
        "ws_a": "workspace_admin",
        "ws_b": "viewer",
    }


def test_build_authorization_policy_uses_trusted_scope_not_client_claim(
    tmp_path: Path,
) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    alice = store.create_user("alice", "secret-a")
    store.grant_membership(alice.user_id, "ws_trusted", role="member")
    policy = build_authorization_policy()
    assignments = load_role_assignments(store, alice.user_id)
    assert (
        policy.allows(
            assignments, "project.read", AuthScope.project("ws_trusted", "prj_1")
        )
        is True
    )
    # Client-supplied foreign workspace does not match assignments.
    assert (
        policy.allows(
            assignments, "project.read", AuthScope.project("ws_client", "prj_1")
        )
        is False
    )


def test_disabled_system_admin_not_loaded_into_assignments(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    alice = store.create_user("alice", "secret-a")
    bob = store.create_user("bob", "secret-b")
    store.grant_system_admin(alice.user_id)
    store.grant_system_admin(bob.user_id)
    store.disable_system_admin(bob.user_id)
    assignments = load_role_assignments(store, bob.user_id)
    assert assignments.system_roles == ()
