"""HTTP workspace audit event list (#450)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_audit_event_store, build_auth_store, clear_auth_store_cache
from domain.auth.audit import make_audit_event
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_AUDIT = "/api/v1/workspace/audit/events"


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


def _login(client: TestClient, username: str, password: str = "secret-password") -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text


def _provision_admin_member(*, workspace_id: str = "ws_a"):
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(admin.user_id, workspace_id, role="workspace_admin")
    return store, admin


def test_unauthenticated_audit_list_is_401(auth_env) -> None:
    response = _client().get(_AUDIT)
    assert response.status_code == 401


def test_member_without_audit_read_is_403(auth_env) -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("member", "secret-password")
    store.grant_membership(user.user_id, "ws_a", role="member")
    client = _client()
    _login(client, "member")
    response = client.get(_AUDIT)
    assert response.status_code == 403


def test_system_admin_without_membership_is_403(auth_env) -> None:
    """#509: admin with zero memberships and no selection still cannot invent scope."""
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    client = _client()
    _login(client, "admin")
    response = client.get(_AUDIT)
    assert response.status_code == 403


def test_audit_list_returns_only_trusted_workspace_events(auth_env) -> None:
    store, admin = _provision_admin_member(workspace_id="ws_a")
    audit = build_audit_event_store(get_settings())
    local = make_audit_event(
        actor_user_id=admin.user_id,
        workspace_id="ws_a",
        action="authz.deny",
        resource_kind="project",
        resource_id=None,
        outcome="denied",
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    foreign = make_audit_event(
        actor_user_id="user_b",
        workspace_id="ws_b",
        action="authz.deny",
        resource_kind="project",
        resource_id=None,
        outcome="denied",
        occurred_at="2026-12-03T12:00:01+00:00",
    )
    audit.append(local)
    audit.append(foreign)

    client = _client()
    _login(client, "admin")
    response = client.get(_AUDIT)
    assert response.status_code == 200, response.text
    assert response.headers.get("cache-control") == "no-store"
    body = response.json()
    assert [item["event_id"] for item in body["events"]] == [local.event_id]
    assert all(item["workspace_id"] == "ws_a" for item in body["events"])
    assert "ws_b" not in response.text
    assert foreign.event_id not in response.text
    _ = store


def test_audit_list_clamps_limit(auth_env) -> None:
    store, admin = _provision_admin_member()
    audit = build_audit_event_store(get_settings())
    for index in range(5):
        audit.append(
            make_audit_event(
                actor_user_id=admin.user_id,
                workspace_id="ws_a",
                action="mcp.deny",
                resource_kind="mcp_tool",
                resource_id=None,
                outcome="denied",
                occurred_at=f"2026-12-03T12:00:0{index}+00:00",
            )
        )
    client = _client()
    _login(client, "admin")
    assert len(client.get(f"{_AUDIT}?limit=2").json()["events"]) == 2
    assert len(client.get(f"{_AUDIT}?limit=0").json()["events"]) == 1
    assert len(client.get(f"{_AUDIT}?limit=999").json()["events"]) == 5
    _ = store


def test_system_admin_selects_active_workspace_without_membership(auth_env) -> None:
    """#509: active System Admin may PUT /me/workspace without membership."""
    from presentation.http.auth_session import CSRF_HEADER

    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.create_workspace(
        "ws_a", name="Acme", created_by_user_id=admin.user_id
    )

    client = _client()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]
    select = client.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "ws_a"},
        headers={CSRF_HEADER: csrf},
    )
    assert select.status_code == 200, select.text
    assert select.json()["workspace_id"] == "ws_a"

    response = client.get(_AUDIT)
    assert response.status_code == 200, response.text


def test_system_admin_revoked_loses_membership_independent_access(auth_env) -> None:
    """#509: revoke removes bypass on the next protected request."""
    from presentation.http.auth_session import CSRF_HEADER

    store = build_auth_store(get_settings())
    keeper = store.create_user("keeper", "secret-password")
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(keeper.user_id)
    store.grant_system_admin(admin.user_id)
    store.create_workspace(
        "ws_a", name="Acme", created_by_user_id=keeper.user_id
    )

    client = _client()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    csrf = login.json()["csrf_token"]
    assert (
        client.put(
            "/api/v1/me/workspace",
            json={"workspace_id": "ws_a"},
            headers={CSRF_HEADER: csrf},
        ).status_code
        == 200
    )
    assert client.get(_AUDIT).status_code == 200

    store.revoke_system_admin(admin.user_id)
    denied = client.get(_AUDIT)
    assert denied.status_code == 403


def test_system_admin_cannot_select_archived_workspace(auth_env) -> None:
    from presentation.http.auth_session import CSRF_HEADER
    import sqlite3

    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.create_workspace(
        "ws_live", name="Live", created_by_user_id=admin.user_id
    )
    settings = get_settings()
    with sqlite3.connect(settings.auth.sql_path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO auth_workspaces "
            "(workspace_id, name, lifecycle, created_at, updated_at) "
            "VALUES ('ws_old', 'Old', 'archived', 't', 't')"
        )
        connection.commit()

    client = _client()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    csrf = login.json()["csrf_token"]
    denied = client.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "ws_old"},
        headers={CSRF_HEADER: csrf},
    )
    assert denied.status_code == 403
