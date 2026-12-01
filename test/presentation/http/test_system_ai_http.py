"""HTTP provider-first System AI Settings (#465 UX)."""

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


def _admin(auth_env) -> tuple[TestClient, str]:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    return _login("admin")


def test_unauthenticated_providers_and_defaults_are_401(auth_env) -> None:
    client = _client()
    assert client.get("/api/v1/system/ai/providers").status_code == 401
    assert client.get("/api/v1/system/ai/defaults").status_code == 401
    assert (
        client.put(
            "/api/v1/system/ai/providers/openrouter",
            json={"api_key": _SECRET},
        ).status_code
        == 401
    )


def test_empty_providers_then_openrouter_and_ollama_independent(auth_env) -> None:
    client, csrf = _admin(auth_env)
    empty = client.get("/api/v1/system/ai/providers")
    assert empty.status_code == 200, empty.text
    assert empty.headers.get("cache-control") == "no-store"
    assert empty.json() == []

    missing_csrf = client.put(
        "/api/v1/system/ai/providers/openrouter",
        json={
            "base_url": "https://openrouter.ai/api/v1",
            "request_timeout": 60,
            "api_key": _SECRET,
        },
    )
    assert missing_csrf.status_code == 403
    assert _SECRET not in missing_csrf.text

    openrouter = client.put(
        "/api/v1/system/ai/providers/openrouter",
        json={
            "base_url": "https://openrouter.ai/api/v1",
            "request_timeout": 60,
            "api_key": _SECRET,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert openrouter.status_code == 200, openrouter.text
    card = openrouter.json()
    assert card["provider"] == "openrouter"
    assert card["status"] == "configured"
    assert card["credential_status"] == "active"
    assert card["credential_key_hint"] == _SECRET[-4:]
    assert "api_key" not in card
    assert "credential_id" not in card
    assert _SECRET not in openrouter.text

    ollama = client.put(
        "/api/v1/system/ai/providers/ollama",
        json={
            "base_url": "http://localhost:11434",
            "request_timeout": 30,
            "probe_timeout": 5,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert ollama.status_code == 200, ollama.text
    assert ollama.json()["provider"] == "ollama"
    assert "api_key" not in ollama.json()

    listed = client.get("/api/v1/system/ai/providers")
    assert {item["provider"] for item in listed.json()} == {"openrouter", "ollama"}


def test_models_defaults_and_disable_guard(auth_env) -> None:
    client, csrf = _admin(auth_env)
    assert (
        client.put(
            "/api/v1/system/ai/providers/openrouter",
            json={"api_key": _SECRET, "request_timeout": 60},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    chat = client.post(
        "/api/v1/system/ai/providers/openrouter/models",
        json={
            "model_id": "openai/gpt-4o-mini",
            "display_name": "GPT-4o mini",
            "supports_chat": True,
            "supports_embedding": False,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert chat.status_code == 200, chat.text
    assert chat.json()["via_label"] == "via OpenRouter"
    assert chat.json()["model_id"] == "openai/gpt-4o-mini"

    embed = client.post(
        "/api/v1/system/ai/providers/openrouter/models",
        json={
            "model_id": "openai/text-embedding-3-small",
            "supports_chat": False,
            "supports_embedding": True,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert embed.status_code == 200, embed.text

    models = client.get("/api/v1/system/ai/providers/openrouter/models")
    assert models.status_code == 200
    assert len(models.json()) == 2

    saved = client.put(
        "/api/v1/system/ai/defaults",
        json={
            "chat_provider": "openrouter",
            "chat_model": "openai/gpt-4o-mini",
            "embedding_provider": "openrouter",
            "embedding_model": "openai/text-embedding-3-small",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["rewrite_note"].startswith("Uses the Chat")
    assert saved.json()["judge_note"].startswith("Not available")

    blocked = client.post(
        "/api/v1/system/ai/providers/openrouter/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked.status_code == 422
    assert "defaults" in blocked.json()["detail"].lower()

    clear = client.put(
        "/api/v1/system/ai/defaults",
        json={
            "chat_provider": None,
            "chat_model": None,
            "embedding_provider": None,
            "embedding_model": None,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert clear.status_code == 200, clear.text
    disabled = client.post(
        "/api/v1/system/ai/providers/openrouter/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["status"] == "disabled"

    enabled = client.post(
        "/api/v1/system/ai/providers/openrouter/enable",
        headers={"X-CSRF-Token": csrf},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["status"] == "configured"
    assert enabled.json()["credential_status"] == "active"


@pytest.mark.parametrize("role", ["workspace_admin", "member", "viewer"])
def test_workspace_roles_denied_even_with_csrf(auth_env, role: str) -> None:
    store = build_auth_store(get_settings())
    user = store.create_user(role, "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role=role)
    client, csrf = _login(role)
    assert client.get("/api/v1/system/ai/providers").status_code == 403
    put = client.put(
        "/api/v1/system/ai/providers/openrouter",
        json={"api_key": _SECRET, "request_timeout": 60},
        headers={"X-CSRF-Token": csrf},
    )
    assert put.status_code == 403
    assert _SECRET not in put.text


def test_openapi_marks_openrouter_key_write_only(auth_env) -> None:
    schema = _client().get("/openapi.json").json()
    request = schema["components"]["schemas"]["OpenRouterProviderBody"]
    assert "api_key" in request["properties"]
    key_schema = request["properties"]["api_key"]
    assert (
        key_schema.get("writeOnly") is True
        or key_schema.get("format") == "password"
        or any(
            isinstance(item, dict)
            and (item.get("writeOnly") is True or item.get("format") == "password")
            for item in key_schema.get("anyOf", [])
        )
    )
    assert "api_key" not in schema["components"]["schemas"]["ProviderCardResponse"][
        "properties"
    ]
    assert "OllamaProviderBody" in schema["components"]["schemas"]
    assert "api_key" not in schema["components"]["schemas"]["OllamaProviderBody"][
        "properties"
    ]
