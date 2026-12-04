"""HTTP permission schemes and scoped grants (#563) — S4."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME_ID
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
    response = client.get(f"{_SYSTEM}/permission-schemes")
    assert response.status_code == 401


def test_custom_role_routes_are_gone(auth_env) -> None:
    _admin_and_target()
    client = _client()
    csrf = _login(client, "admin")
    headers = {CSRF_HEADER: csrf}
    assert client.get(f"{_SYSTEM}/custom-roles").status_code == 404
    assert (
        client.post(
            f"{_SYSTEM}/custom-roles",
            json={"name": "X", "permissions": ["system.settings.manage"]},
            headers=headers,
        ).status_code
        == 404
    )
    assert client.get(f"{_WORKSPACE}/custom-roles").status_code in {401, 404}


def test_system_scheme_list_grant_and_effective_permissions(auth_env) -> None:
    store, admin, target = _admin_and_target()
    client = _client()
    csrf = _login(client, "admin")
    headers = {CSRF_HEADER: csrf}

    listed = client.get(f"{_SYSTEM}/permission-schemes")
    assert listed.status_code == 200, listed.text
    schemes = listed.json()
    assert len(schemes) >= 1
    assert any(item["scheme_id"] == DEFAULT_PERMISSION_SCHEME_ID for item in schemes)
    for scheme in schemes:
        assert "workspace_id" not in scheme
        assert "bindings" in scheme

    detail = client.get(
        f"{_SYSTEM}/permission-schemes/{DEFAULT_PERMISSION_SCHEME_ID}"
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["scheme_id"] == DEFAULT_PERMISSION_SCHEME_ID
    assert detail.json()["bindings"]

    granted = client.post(
        f"{_SYSTEM}/permission-grants",
        json={"user_id": target.user_id, "permission": "system.users.manage"},
        headers=headers,
    )
    assert granted.status_code == 201, granted.text

    also = client.post(
        f"{_SYSTEM}/permission-grants",
        json={"user_id": target.user_id, "permission": "system.settings.manage"},
        headers=headers,
    )
    assert also.status_code == 201, also.text

    effective = client.get(
        f"{_SYSTEM}/principals/{target.user_id}/effective-permissions"
    )
    assert effective.status_code == 200, effective.text
    permissions = {item["permission"]: item["sources"] for item in effective.json()}
    assert "system.settings.manage" in permissions
    assert any(
        source["type"] == "direct_grant"
        for source in permissions["system.settings.manage"]
    )
    assert "system.users.manage" in permissions
    source_types = {
        source["type"]
        for sources in permissions.values()
        for source in sources
    }
    assert source_types <= {"fixed_role", "permission_scheme", "direct_grant"}
    assert "custom_role" not in source_types

    me_target_client = _client()
    _login(me_target_client, "target")
    me = me_target_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["permissions"] == [
        "system.settings.manage",
        "system.users.manage",
    ]

    revoke = client.request(
        "DELETE",
        f"{_SYSTEM}/permission-grants",
        json={"user_id": target.user_id, "permission": "system.users.manage"},
        headers=headers,
    )
    assert revoke.status_code == 204

    other = _client()
    _login(other, "target")
    forbidden = other.get(f"{_SYSTEM}/permission-schemes")
    assert forbidden.status_code == 403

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

    active = client.get(f"{_WORKSPACE}/permission-scheme")
    assert active.status_code == 200, active.text
    assert active.json()["scheme_id"] == DEFAULT_PERMISSION_SCHEME_ID
    assert "ws_b" not in active.text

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
    perms = {item["permission"]: item["sources"] for item in effective.json()}
    assert "project.write" in perms
    assert any(s["type"] == "direct_grant" for s in perms["project.write"])
    assert any(
        s["type"] == "permission_scheme"
        for sources in perms.values()
        for s in sources
    )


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


def test_workspace_scheme_requires_membership_manage(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    member = store.create_user("member", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    store.grant_membership(member.user_id, "ws_a", role="member")

    client = _client()
    csrf = _login(client, "member")
    headers = {CSRF_HEADER: csrf}
    select = client.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "ws_a"},
        headers=headers,
    )
    assert select.status_code == 200, select.text
    denied = client.get(f"{_WORKSPACE}/permission-scheme")
    assert denied.status_code == 403
