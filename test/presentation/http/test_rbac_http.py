"""HTTP custom roles and scoped grants (#538) — S5."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.auth_session import CSRF_HEADER
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_SYSTEM = "/api/v1/system/rbac"
_WORKSPACE = "/api/v1/workspace/rbac"


@pytest.fixture
def auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("AUTH_LOGIN_MAX_FAILURES", "3")
    monkeypatch.setenv("AUTH_LOGIN_LOCKOUT_SECONDS", "600")
    monkeypatch.setenv("AUTH_SESSION_TTL_SECONDS", "3600")
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(client: TestClient, username: str, password: str = "secret-password") -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def _admin_and_target():
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    target = store.create_user("target", "secret-password")
    store.grant_system_admin(admin.user_id)
    return store, admin, target


def test_unauthenticated_system_rbac_is_401(auth_env) -> None:
    client = _client()
    response = client.get(f"{_SYSTEM}/custom-roles")
    assert response.status_code == 401


def test_create_system_custom_role_requires_csrf(auth_env) -> None:
    _admin_and_target()
    client = _client()
    _login(client, "admin")
    denied = client.post(
        f"{_SYSTEM}/custom-roles",
        json={"name": "SettingsManagers", "permissions": ["system.settings.manage"]},
    )
    assert denied.status_code == 403


def test_system_custom_role_crud_grant_and_effective_permissions(auth_env) -> None:
    store, admin, target = _admin_and_target()
    client = _client()
    csrf = _login(client, "admin")
    headers = {CSRF_HEADER: csrf}

    created = client.post(
        f"{_SYSTEM}/custom-roles",
        json={"name": "SettingsManagers", "permissions": ["system.settings.manage"]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    role = created.json()
    assert role["name"] == "SettingsManagers"
    assert role["scope_kind"] == "system"
    role_id = role["role_id"]

    listed = client.get(f"{_SYSTEM}/custom-roles")
    assert listed.status_code == 200
    assert any(item["role_id"] == role_id for item in listed.json())

    assigned = client.post(
        f"{_SYSTEM}/custom-roles/{role_id}/assignments",
        json={"user_id": target.user_id},
        headers=headers,
    )
    assert assigned.status_code == 204

    assignments = client.get(f"{_SYSTEM}/custom-roles/{role_id}/assignments")
    assert assignments.status_code == 200, assignments.text
    assignment_rows = assignments.json()
    assert len(assignment_rows) == 1
    assert assignment_rows[0]["user_id"] == target.user_id
    assert assignment_rows[0]["username"] == "target"
    assert "assigned_at" in assignment_rows[0]

    granted = client.post(
        f"{_SYSTEM}/permission-grants",
        json={"user_id": target.user_id, "permission": "system.users.manage"},
        headers=headers,
    )
    assert granted.status_code == 201, granted.text

    effective = client.get(
        f"{_SYSTEM}/principals/{target.user_id}/effective-permissions"
    )
    assert effective.status_code == 200, effective.text
    permissions = {item["permission"]: item["sources"] for item in effective.json()}
    assert "system.settings.manage" in permissions
    assert any(source["type"] == "custom_role" for source in permissions["system.settings.manage"])
    assert "system.users.manage" in permissions
    assert any(source["type"] == "direct_grant" for source in permissions["system.users.manage"])

    # /me reflects effective system permissions including custom roles/grants (#454)
    me_target_client = _client()
    _login(me_target_client, "target")
    me = me_target_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["permissions"] == [
        "system.settings.manage",
        "system.users.manage",
    ]

    in_use = client.delete(f"{_SYSTEM}/custom-roles/{role_id}", headers=headers)
    assert in_use.status_code == 409

    unassign = client.delete(
        f"{_SYSTEM}/custom-roles/{role_id}/assignments/{target.user_id}",
        headers=headers,
    )
    assert unassign.status_code == 204
    deleted = client.delete(f"{_SYSTEM}/custom-roles/{role_id}", headers=headers)
    assert deleted.status_code == 204

    revoke = client.request(
        "DELETE",
        f"{_SYSTEM}/permission-grants",
        json={"user_id": target.user_id, "permission": "system.users.manage"},
        headers=headers,
    )
    assert revoke.status_code == 204

    # non-manager cannot list
    other = _client()
    _login(other, "target")
    forbidden = other.get(f"{_SYSTEM}/custom-roles")
    assert forbidden.status_code == 403

    # self-read effective still allowed
    self_view = other.get(
        f"{_SYSTEM}/principals/{target.user_id}/effective-permissions"
    )
    assert self_view.status_code == 200
    assert store.count_enabled_system_admins() == 1
    assert admin.user_id


def test_workspace_routes_use_selected_workspace_not_body_scope(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    member = store.create_user("member", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    store.grant_membership(member.user_id, "ws_a", role="member")

    client = _client()
    csrf = _login(client, "admin")
    headers = {CSRF_HEADER: csrf}
    select = client.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "ws_a"},
        headers=headers,
    )
    assert select.status_code == 200, select.text

    created = client.post(
        f"{_WORKSPACE}/custom-roles",
        json={"name": "Readers", "permissions": ["project.read"]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["scope_kind"] == "workspace"
    assert created.json()["workspace_id"] == "ws_a"

    grant = client.post(
        f"{_WORKSPACE}/permission-grants",
        json={"user_id": member.user_id, "permission": "project.write"},
        headers=headers,
    )
    assert grant.status_code == 201, grant.text
    assert grant.json()["workspace_id"] == "ws_a"

    effective = client.get(
        f"{_WORKSPACE}/principals/{member.user_id}/effective-permissions"
    )
    assert effective.status_code == 200, effective.text
    perms = {item["permission"] for item in effective.json()}
    assert "project.write" in perms


def test_foreign_principal_sanitized_404(auth_env) -> None:
    _admin_and_target()
    client = _client()
    csrf = _login(client, "admin")
    headers = {CSRF_HEADER: csrf}
    response = client.post(
        f"{_SYSTEM}/permission-grants",
        json={"user_id": "usr_missing", "permission": "system.settings.manage"},
        headers=headers,
    )
    assert response.status_code == 404
    assert "usr_missing" not in response.text


def test_workspace_rbac_rejects_foreign_and_system_role_ids(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    member = store.create_user("member", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    store.grant_membership(admin.user_id, "ws_b", role="workspace_admin")
    store.grant_membership(member.user_id, "ws_b", role="member")

    from application.auth.rbac_mutations import RbacMutations
    from composition.auth.authorization import build_authorization_policy
    from domain.auth.authorization import AssignmentScope

    uc = RbacMutations(
        open_uow=store.rbac_unit_of_work,
        open_read_uow=store.rbac_read_session,
        policy=build_authorization_policy(),
    )
    ws_b_role = uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.workspace("ws_b"),
        name="WsBRole",
        permissions=("project.read",),
    )
    system_role = uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.system(),
        name="SysRole",
        permissions=("system.settings.manage",),
    )

    client = _client()
    csrf = _login(client, "admin")
    headers = {CSRF_HEADER: csrf}
    select = client.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "ws_a"},
        headers=headers,
    )
    assert select.status_code == 200, select.text

    patch_foreign = client.patch(
        f"{_WORKSPACE}/custom-roles/{ws_b_role.role_id}",
        json={"name": "Hijacked"},
        headers=headers,
    )
    assert patch_foreign.status_code == 404

    assign_foreign = client.post(
        f"{_WORKSPACE}/custom-roles/{ws_b_role.role_id}/assignments",
        json={"user_id": member.user_id},
        headers=headers,
    )
    assert assign_foreign.status_code == 404

    patch_system = client.patch(
        f"{_WORKSPACE}/custom-roles/{system_role.role_id}",
        json={"name": "HijackedSystem"},
        headers=headers,
    )
    assert patch_system.status_code == 404

    # Opposite: system routes reject workspace-scoped role ids.
    patch_via_system = client.patch(
        f"{_SYSTEM}/custom-roles/{ws_b_role.role_id}",
        json={"name": "ViaSystem"},
        headers=headers,
    )
    assert patch_via_system.status_code == 404

    # Roles themselves unchanged.
    with store.rbac_read_session() as uow:
        assert uow.get_custom_role(ws_b_role.role_id).name == "WsBRole"
        assert uow.get_custom_role(system_role.role_id).name == "SysRole"
