"""Composition membership mutations authorize then write (#456)."""

from __future__ import annotations

from pathlib import Path

import pytest

from composition.auth.membership_mutations import mutate_workspace_membership
from domain.auth.authorization import CatalogAuthorizationPolicy, RoleAssignments
from domain.auth.membership_mutations import MembershipMutationDenied
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME
from infrastructure.auth.sql_store import SqlAuthStore


def _ws_admin() -> RoleAssignments:
    return RoleAssignments(
        workspace_roles={"ws_a": "workspace_admin"},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )


def test_workspace_admin_sets_member_role(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("bob", "secret-b")
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    store.grant_membership(target.user_id, "ws_a", role="member")
    policy = CatalogAuthorizationPolicy()
    assignments = _ws_admin()
    result = mutate_workspace_membership(
        store=store,
        policy=policy,
        assignments=assignments,
        trusted_workspace_id="ws_a",
        actor_user_id=admin.user_id,
        target_user_id=target.user_id,
        action="set",
        target_role="viewer",
    )
    assert getattr(result, "role") == "viewer"


def test_workspace_admin_cannot_regrant_workspace_admin(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("bob", "secret-b")
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    store.grant_membership(target.user_id, "ws_a", role="member")
    with pytest.raises(MembershipMutationDenied):
        mutate_workspace_membership(
            store=store,
            policy=CatalogAuthorizationPolicy(),
            assignments=_ws_admin(),
            trusted_workspace_id="ws_a",
            actor_user_id=admin.user_id,
            target_user_id=target.user_id,
            action="regrant",
            target_role="workspace_admin",
        )
    assert store.get_membership(target.user_id, "ws_a").role == "member"


def test_workspace_admin_cannot_demote_another_workspace_admin_via_set(
    tmp_path: Path,
) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-a")
    peer = store.create_user("peer", "secret-b")
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    store.grant_membership(peer.user_id, "ws_a", role="workspace_admin")
    with pytest.raises(MembershipMutationDenied):
        mutate_workspace_membership(
            store=store,
            policy=CatalogAuthorizationPolicy(),
            assignments=_ws_admin(),
            trusted_workspace_id="ws_a",
            actor_user_id=admin.user_id,
            target_user_id=peer.user_id,
            action="set",
            target_role="viewer",
        )
    assert store.get_membership(peer.user_id, "ws_a").role == "workspace_admin"


def test_inactive_membership_does_not_authorize_mutations(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("bob", "secret-b")
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    store.disable_membership(admin.user_id, "ws_a")
    store.grant_membership(target.user_id, "ws_a")
    # Assignments omit inactive membership — empty workspace_roles.
    with pytest.raises(MembershipMutationDenied):
        mutate_workspace_membership(
            store=store,
            policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(workspace_roles={}),
            trusted_workspace_id="ws_a",
            actor_user_id=admin.user_id,
            target_user_id=target.user_id,
            action="set",
            target_role="viewer",
        )
