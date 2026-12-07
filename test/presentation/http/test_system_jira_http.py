"""HTTP System Admin Jira OAuth app settings (#570)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_SECRET = "system-jira-oauth-secret-xx"


@pytest.fixture
def auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv(
        "WORKSPACE_CREDENTIAL_MASTER_KEY",
        base64.b64encode(b"\x55" * 32).decode(),
    )
    monkeypatch.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", "1")
    monkeypatch.setenv("DOMAIN_TOOL_PACKS", "")
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(username: str, password: str = "secret-password") -> tuple[TestClient, str]:
    client = _client()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    return client, response.json()["csrf_token"]


def _admin(auth_env) -> tuple[TestClient, str]:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    return _login("admin")


def test_unauthenticated_oauth_apps_are_401(auth_env) -> None:
    client = _client()
    assert client.get("/api/v1/system/jira/oauth-apps").status_code == 401
    assert client.get("/api/v1/system/jira/oauth-apps/cloud").status_code == 401


def test_non_admin_forbidden(auth_env) -> None:
    store = build_auth_store(get_settings())
    store.create_user("member", "secret-password")
    client, csrf = _login("member")
    assert client.get("/api/v1/system/jira/oauth-apps").status_code == 403
    put = client.put(
        "/api/v1/system/jira/oauth-apps/cloud",
        json={
            "client_id": "id",
            "redirect_uri": "https://app.example/cb",
            "frontend_redirect": "https://app.example/docs",
            "client_secret": _SECRET,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert put.status_code == 403
    assert _SECRET not in put.text


def test_admin_list_put_omit_rotate_and_csrf(auth_env) -> None:
    client, csrf = _admin(auth_env)
    empty = client.get("/api/v1/system/jira/oauth-apps")
    assert empty.status_code == 200, empty.text
    assert empty.headers.get("cache-control") == "no-store"
    body = empty.json()
    assert {card["edition"] for card in body} == {"cloud", "data_center"}
    assert all(card["complete"] is False for card in body)

    missing_csrf = client.put(
        "/api/v1/system/jira/oauth-apps/cloud",
        json={
            "client_id": "cloud-id",
            "redirect_uri": "https://app.example/cb",
            "frontend_redirect": "https://app.example/docs",
            "client_secret": _SECRET,
        },
    )
    assert missing_csrf.status_code == 403
    assert _SECRET not in missing_csrf.text

    created = client.put(
        "/api/v1/system/jira/oauth-apps/cloud",
        json={
            "client_id": "cloud-id",
            "redirect_uri": "https://app.example/cb",
            "frontend_redirect": "https://app.example/docs",
            "client_secret": _SECRET,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 200, created.text
    assert created.json()["complete"] is True
    assert created.json()["credential_key_hint"] == _SECRET[-4:]
    assert _SECRET not in created.text

    updated = client.put(
        "/api/v1/system/jira/oauth-apps/cloud",
        json={
            "client_id": "cloud-id-2",
            "redirect_uri": "https://app.example/cb2",
            "frontend_redirect": "https://app.example/docs2",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["client_id"] == "cloud-id-2"
    assert updated.json()["complete"] is True

    rotated = client.post(
        "/api/v1/system/jira/oauth-apps/cloud/rotate-secret",
        json={"client_secret": "rotated-secret-value-yy"},
        headers={"X-CSRF-Token": csrf},
    )
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["credential_key_hint"] == "e-yy"
    assert "rotated-secret-value-yy" not in rotated.text
