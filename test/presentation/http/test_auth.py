"""HTTP auth routes (#182)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_PROBLEM = "application/problem+json"
_ORIGIN = "http://localhost:3000"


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


def _provision(username: str = "alice", password: str = "secret-password") -> None:
    store = build_auth_store(get_settings())
    store.create_user(username, password)


def test_login_requires_trusted_origin(auth_env) -> None:
    _provision()
    client = _client()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    assert response.headers["content-type"].startswith(_PROBLEM)


def test_login_success_sets_cookie_and_csrf(auth_env) -> None:
    _provision()
    client = _client()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    assert response.headers.get("cache-control") == "no-store"
    body = response.json()
    assert body["username"] == "alice"
    assert body["user_id"].startswith("usr_")
    assert body["csrf_token"]
    assert body["permissions"] == []
    assert "secret-password" not in response.text
    assert client.cookies.get("kernector_session")


def test_login_and_me_expose_sorted_system_permissions_for_admin(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(admin.user_id, "ws_a", role="workspace_admin")
    client = _client()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert login.status_code == 200, login.text
    expected = [
        "system.audit.read",
        "system.settings.manage",
        "system.users.manage",
        "system.workspaces.manage",
    ]
    assert login.json()["permissions"] == expected
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["permissions"] == expected
    assert "workspace.projects.manage" not in me.json()["permissions"]


def test_login_and_me_include_permissions_from_custom_role_and_direct_grant(
    auth_env,
) -> None:
    """#454: /me permissions use full assignments (catalog + custom roles/grants)."""
    from application.auth.rbac_mutations import RbacMutations
    from composition.auth import build_authorization_policy
    from domain.auth.authorization import AssignmentScope

    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    user = store.create_user("operator", "secret-password")
    store.grant_system_admin(admin.user_id)
    uc = RbacMutations(
        open_uow=store.rbac_unit_of_work,
        open_read_uow=store.rbac_read_session,
        policy=build_authorization_policy(),
    )
    role = uc.create_custom_role(
        actor_user_id=admin.user_id,
        scope=AssignmentScope.system(),
        name="SettingsManagers",
        permissions=("system.settings.manage",),
    )
    uc.assign_custom_role(
        actor_user_id=admin.user_id,
        role_id=role.role_id,
        target_user_id=user.user_id,
    )
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=user.user_id,
        permission="system.users.manage",
        scope=AssignmentScope.system(),
    )
    client = _client()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "operator", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert login.status_code == 200, login.text
    assert login.json()["permissions"] == [
        "system.settings.manage",
        "system.users.manage",
    ]
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["permissions"] == [
        "system.settings.manage",
        "system.users.manage",
    ]


def test_me_restores_same_csrf_without_rotation(auth_env) -> None:
    _provision()
    client = _client()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    csrf = login.json()["csrf_token"]
    user_id = login.json()["user_id"]
    first = client.get("/api/v1/auth/me")
    second = client.get("/api/v1/auth/me")
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["csrf_token"] == csrf
    assert second.json()["csrf_token"] == csrf
    assert first.json()["user_id"] == user_id
    assert first.headers.get("cache-control") == "no-store"


def test_login_generic_failure_and_lockout(auth_env) -> None:
    _provision()
    client = _client()
    for _ in range(3):
        response = client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "wrong"},
            headers={"Origin": _ORIGIN},
        )
        assert response.status_code == 401
        assert response.json()["code"] == "unauthorized"
        assert "wrong" not in response.text
        assert "alice" not in response.json().get("detail", "").lower()
    # locked — even correct password fails generically
    locked = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert locked.status_code == 401


def test_logout_requires_csrf_and_invalidates(auth_env) -> None:
    _provision()
    client = _client()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    csrf = login.json()["csrf_token"]
    denied = client.post("/api/v1/auth/logout")
    assert denied.status_code == 403
    ok = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf},
    )
    assert ok.status_code == 204
    assert ok.headers.get("cache-control") == "no-store"
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 401
    # Stale/missing session must clear the cookie so the Hub login gate can recover.
    assert "kernector_session=" in me.headers.get("set-cookie", "")


def test_user_id_stable_across_relogin(auth_env) -> None:
    _provision()
    client = _client()
    first = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    user_id = first.json()["user_id"]
    client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": first.json()["csrf_token"]},
    )
    second = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert second.json()["user_id"] == user_id
    assert second.json()["csrf_token"] != first.json()["csrf_token"]
