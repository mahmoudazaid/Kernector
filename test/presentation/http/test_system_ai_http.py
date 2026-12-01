"""HTTP System AI Settings foundation (#465)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_SECRET = "sk-http-openrouter-secret-value"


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


def _put_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "primary_provider": "openrouter",
        "provider_base_url": "https://openrouter.ai/api/v1",
        "default_chat_model": "openai/gpt-4o-mini",
        "allowed_chat_models": ["openai/gpt-4o-mini"],
        "embedding_model": "openai/text-embedding-3-small",
        "provider_timeout": 60.0,
        "openrouter_api_key": _SECRET,
    }
    body.update(overrides)
    return body


def test_unauthenticated_system_ai_is_401(auth_env) -> None:
    client = _client()
    assert client.get("/api/v1/system/ai").status_code == 401
    assert client.put("/api/v1/system/ai", json=_put_body()).status_code == 401


def test_system_admin_without_workspace_can_get_and_put(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    client, csrf = _login("admin")

    empty = client.get("/api/v1/system/ai")
    assert empty.status_code == 200, empty.text
    assert empty.headers.get("cache-control") == "no-store"
    assert empty.json()["configured"] is False
    assert empty.json()["openrouter_credential_status"] == "missing"
    assert "workspace_id" not in empty.json()
    assert "openrouter_api_key" not in empty.json()
    assert "credential_id" not in empty.json()

    missing_csrf = client.put("/api/v1/system/ai", json=_put_body())
    assert missing_csrf.status_code == 403
    assert _SECRET not in missing_csrf.text

    bad_csrf = client.put(
        "/api/v1/system/ai",
        json=_put_body(),
        headers={"X-CSRF-Token": "not-the-token"},
    )
    assert bad_csrf.status_code == 403
    assert _SECRET not in bad_csrf.text

    saved = client.put(
        "/api/v1/system/ai",
        json=_put_body(),
        headers={"X-CSRF-Token": csrf},
    )
    assert saved.status_code == 200, saved.text
    payload = saved.json()
    assert payload["configured"] is True
    assert payload["openrouter_credential_status"] == "active"
    assert payload["openrouter_credential_key_hint"] == _SECRET[-4:]
    assert _SECRET not in saved.text
    assert "openrouter_api_key" not in payload
    assert "credential_id" not in payload
    assert "workspace_id" not in payload
    assert saved.headers.get("cache-control") == "no-store"


@pytest.mark.parametrize("role", ["workspace_admin", "member", "viewer"])
def test_workspace_roles_denied_even_with_csrf(auth_env, role: str) -> None:
    store = build_auth_store(get_settings())
    user = store.create_user(role, "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role=role)
    client, csrf = _login(role)
    got = client.get("/api/v1/system/ai")
    assert got.status_code == 403
    put = client.put(
        "/api/v1/system/ai",
        json=_put_body(),
        headers={"X-CSRF-Token": csrf},
    )
    assert put.status_code == 403
    assert _SECRET not in put.text


def test_openapi_marks_request_key_write_only_and_response_redacted(auth_env) -> None:
    schema = _client().get("/openapi.json").json()
    request = schema["components"]["schemas"]["SystemAiSettingsUpdate"]
    response = schema["components"]["schemas"]["SystemAiSettingsResponse"]
    assert "openrouter_api_key" in request["properties"]
    key_schema = request["properties"]["openrouter_api_key"]
    # nullable SecretStr may be wrapped; accept writeOnly on property or anyOf branch
    assert (
        key_schema.get("writeOnly") is True
        or key_schema.get("format") == "password"
        or any(
            isinstance(item, dict)
            and (item.get("writeOnly") is True or item.get("format") == "password")
            for item in key_schema.get("anyOf", [])
        )
    )
    assert "openrouter_api_key" not in response["properties"]
    assert "api_key" not in response["properties"]
    assert "credential_id" not in response["properties"]
    assert "encrypted_secret" not in response["properties"]
    assert "nonce" not in response["properties"]
