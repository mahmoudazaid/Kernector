"""Direct grants, audit, and RBAC UoW (#563) — S4."""

from __future__ import annotations

from pathlib import Path

from domain.auth.authorization import AssignmentScope
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME_ID
from infrastructure.auth.sql_store import SqlAuthStore
from application.auth.rbac_mutations import RbacMutations
from composition.auth.authorization import build_authorization_policy


def _store(tmp_path: Path) -> SqlAuthStore:
    return SqlAuthStore(tmp_path / "auth.sqlite")


def _mutations(store: SqlAuthStore) -> RbacMutations:
    return RbacMutations(
        open_uow=store.rbac_unit_of_work,
        policy=build_authorization_policy(),
    )


def test_idempotent_grant_does_not_duplicate_or_audit(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("target", "secret-b")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    first = uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=target.user_id,
        permission="system.settings.manage",
        scope=AssignmentScope.system(),
    )
    second = uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=target.user_id,
        permission="system.settings.manage",
        scope=AssignmentScope.system(),
    )
    assert first == second
    with store.rbac_unit_of_work() as uow:
        events = [e for e in uow.list_audit_events() if e.action == "permission.grant"]
        assignments = uow.load_assignments(target.user_id)
    assert len(events) == 1
    assert len(assignments.direct_grants) == 1


def test_workspace_grant_ignored_when_membership_inactive(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    member = store.create_user("member", "secret-b")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(member.user_id, "ws_a", role="member")
    uc = _mutations(store)
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=member.user_id,
        permission="project.read",
        scope=AssignmentScope.workspace("ws_a"),
    )
    store.disable_membership(member.user_id, "ws_a")
    with store.rbac_unit_of_work() as uow:
        assignments = uow.load_assignments(member.user_id)
    assert assignments.direct_grants == ()
    assert assignments.workspace_schemes == {}


def test_list_permission_schemes_returns_seeded_default(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    store.grant_system_admin(admin.user_id)
    with store.rbac_read_session() as uow:
        schemes = uow.list_permission_schemes()
        default = uow.get_permission_scheme(DEFAULT_PERMISSION_SCHEME_ID)
    assert any(s.scheme_id == DEFAULT_PERMISSION_SCHEME_ID for s in schemes)
    assert default is not None
    assert default.bindings


def test_membership_gets_active_scheme_row(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(admin.user_id, "ws_new", role="workspace_admin")
    with store.rbac_read_session() as uow:
        scheme = uow.get_workspace_active_scheme("ws_new")
    assert scheme is not None
    assert scheme.scheme_id == DEFAULT_PERMISSION_SCHEME_ID


def test_count_enabled_system_admins_unaffected_by_grants(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("target", "secret-b")
    store.grant_system_admin(admin.user_id)
    before = store.count_enabled_system_admins()
    uc = _mutations(store)
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=target.user_id,
        permission="system.users.manage",
        scope=AssignmentScope.system(),
    )
    assert store.count_enabled_system_admins() == before == 1


def test_delete_user_clears_permission_grant(tmp_path: Path) -> None:
    store = _store(tmp_path)
    admin = store.create_user("admin", "secret-a")
    target = store.create_user("target", "secret-b")
    store.grant_system_admin(admin.user_id)
    uc = _mutations(store)
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=target.user_id,
        permission="system.users.manage",
        scope=AssignmentScope.system(),
    )

    assert store.delete_user(target.user_id) is True
    assert store.get_user(target.user_id) is None
    with store.rbac_read_session() as uow:
        assignments = uow.load_assignments(target.user_id)
    assert assignments.direct_grants == ()
