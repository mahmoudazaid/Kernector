"""HTTP POST /api/v1/workspaces (#583 Seam 7)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_WORKSPACES = "/api/v1/workspaces"


@pytest.fixture
def auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("AUTH_LOGIN_MAX_FAILURES", "3")
    monkeypatch.setenv("AUTH_LOGIN_LOCKOUT_SECONDS", "600")
    monkeypatch.setenv("AUTH_SESSION_TTL_SECONDS", "3600")
    yield tmp_path
    clear_auth_store_cache()
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(client: TestClient, username: str) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def _post(client: TestClient, csrf: str, body: dict) -> object:
    return client.post(
        _WORKSPACES,
        json=body,
        headers={"Origin": _ORIGIN, "X-CSRF-Token": csrf},
    )


def test_create_requires_auth(auth_env) -> None:
    assert _client().post(_WORKSPACES, json={"workspace_id": "a", "name": "A"}).status_code == 401


def test_create_requires_csrf(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    client = _client()
    _login(client, "admin")
    response = client.post(
        _WORKSPACES,
        json={"workspace_id": "ws_new", "name": "New"},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 403


def test_forbidden_malformed_audits_denied(auth_env: Path) -> None:
    store = build_auth_store(get_settings())
    store.create_user("plain", "secret-password")
    client = _client()
    csrf = _login(client, "plain")
    response = _post(client, csrf, {"workspace_id": "!!!", "name": ""})
    assert response.status_code == 403

    with sqlite3.connect(auth_env / "auth.sqlite") as connection:
        row = connection.execute(
            "SELECT workspace_id, outcome, detail_code "
            "FROM auth_workspace_lifecycle_audit"
        ).fetchone()
        assert row == (None, "denied", "forbidden")


def test_forbidden_structurally_invalid_body_audits_denied(
    auth_env: Path,
) -> None:
    store = build_auth_store(get_settings())
    store.create_user("plain", "secret-password")
    client = _client()
    csrf = _login(client, "plain")
    response = _post(client, csrf, {"name": 1})
    assert response.status_code == 403

    with sqlite3.connect(auth_env / "auth.sqlite") as connection:
        row = connection.execute(
            "SELECT workspace_id, outcome, detail_code "
            "FROM auth_workspace_lifecycle_audit"
        ).fetchone()
        assert row == (None, "denied", "forbidden")


def test_admin_creates_201_and_lists_row(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    client = _client()
    csrf = _login(client, "admin")
    created = _post(
        client, csrf, {"workspace_id": "ws_new", "name": "  New Space  "}
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body == {
        "id": "ws_new",
        "name": "New Space",
        "lifecycle": "active",
        "created_by_user_id": admin.user_id,
    }

    listed = client.get(_WORKSPACES).json()
    assert listed["available_actions"] == ["create_workspace"]
    by_id = {row["id"]: row for row in listed["workspaces"]}
    assert "ws_new" in by_id
    # #509: active System Admin gets enter without membership (no synthetic role).
    assert by_id["ws_new"]["role"] is None
    assert by_id["ws_new"]["available_actions"] == ["enter_workspace"]


def test_duplicate_is_409(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    client = _client()
    csrf = _login(client, "admin")
    assert (
        _post(client, csrf, {"workspace_id": "ws_dup", "name": "One"}).status_code
        == 201
    )
    second = _post(client, csrf, {"workspace_id": "ws_dup", "name": "Two"})
    assert second.status_code == 409
    assert second.json()["detail"] == "workspace_id_taken"


def test_invalid_name_is_422(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    client = _client()
    csrf = _login(client, "admin")
    response = _post(client, csrf, {"workspace_id": "ws_ok", "name": ""})
    assert response.status_code == 422


def test_null_body_unauthorized_audits_denied(auth_env: Path) -> None:
    store = build_auth_store(get_settings())
    store.create_user("plain", "secret-password")
    client = _client()
    csrf = _login(client, "plain")
    response = client.post(
        _WORKSPACES,
        content=b"null",
        headers={
            "Origin": _ORIGIN,
            "X-CSRF-Token": csrf,
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 403

    with sqlite3.connect(auth_env / "auth.sqlite") as connection:
        row = connection.execute(
            "SELECT workspace_id, outcome, detail_code "
            "FROM auth_workspace_lifecycle_audit"
        ).fetchone()
        assert row == (None, "denied", "forbidden")


def test_absent_body_unauthorized_audits_denied(auth_env: Path) -> None:
    store = build_auth_store(get_settings())
    store.create_user("plain", "secret-password")
    client = _client()
    csrf = _login(client, "plain")
    response = client.post(
        _WORKSPACES,
        headers={"Origin": _ORIGIN, "X-CSRF-Token": csrf},
    )
    assert response.status_code == 403

    with sqlite3.connect(auth_env / "auth.sqlite") as connection:
        row = connection.execute(
            "SELECT workspace_id, outcome, detail_code "
            "FROM auth_workspace_lifecycle_audit"
        ).fetchone()
        assert row == (None, "denied", "forbidden")


def test_null_body_admin_audits_invalid_body(auth_env: Path) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    client = _client()
    csrf = _login(client, "admin")
    response = client.post(
        _WORKSPACES,
        content=b"null",
        headers={
            "Origin": _ORIGIN,
            "X-CSRF-Token": csrf,
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 422

    with sqlite3.connect(auth_env / "auth.sqlite") as connection:
        row = connection.execute(
            "SELECT workspace_id, outcome, detail_code "
            "FROM auth_workspace_lifecycle_audit"
        ).fetchone()
        assert row == (None, "invalid", "invalid_body")


def test_openapi_includes_post_workspaces(auth_env) -> None:
    schema = _client().get("/openapi.json").json()
    assert "post" in schema["paths"][_WORKSPACES]
    post = schema["paths"][_WORKSPACES]["post"]
    assert "201" in post["responses"]
    assert "403" in post["responses"]
    assert "409" in post["responses"]
    assert "422" in post["responses"]
    body_schema = post["requestBody"]["content"]["application/json"]["schema"]
    assert body_schema == {"$ref": "#/components/schemas/CreateWorkspaceBody"}
    assert "CreateWorkspaceBody" in schema["components"]["schemas"]
    create_body = schema["components"]["schemas"]["CreateWorkspaceBody"]
    assert set(create_body["required"]) == {"workspace_id", "name"}
