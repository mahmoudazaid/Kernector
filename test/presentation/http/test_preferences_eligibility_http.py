"""HTTP preference eligibility against System AI registry (#36)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from domain.providers.model_capabilities import ModelCapability
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import (
    SqlSystemAiProvidersRepository,
)
from presentation.http.app import create_app
from presentation.http.deps import get_settings
from test.infrastructure.providers.system_ai_providers_contract import (
    _verify_models,
)

_ORIGIN = "http://localhost:3000"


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
    monkeypatch.setenv("OPENROUTER_MODELS", "env-only-model")
    monkeypatch.setenv("OPENROUTER_MODEL", "env-only-model")
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("DOMAIN_TOOL_PACKS", "")
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(username: str = "alice") -> tuple[TestClient, str]:
    store = build_auth_store(get_settings())
    store.create_user(username, "secret-password")
    client = _client()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    return client, response.json()["csrf_token"]


def _repo() -> SqlSystemAiProvidersRepository:
    settings = get_settings()
    assert settings.document_catalog.sql_path is not None
    crypto = SecretCrypto(
        master_key=settings.credential_vault.master_key,
        key_version=settings.credential_vault.key_version,
    )
    return SqlSystemAiProvidersRepository(
        settings.document_catalog.sql_path, crypto=crypto
    )


def _seed_openrouter_chat(model_id: str = "openai/sql-chat") -> None:
    repo = _repo()
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        api_key="sk-prefs-eligibility",
        actor_user_id="usr_admin",
    )
    repo.add_model("openrouter", model_id=model_id, display_name=None)
    _verify_models(
        repo,
        "openrouter",
        [(model_id, frozenset({ModelCapability.CHAT}))],
    )
    repo.set_model_enabled("openrouter", model_id, enabled=True)


def _seed_ollama_chat(model_id: str = "llama3.2") -> None:
    repo = _repo()
    repo.upsert_ollama(
        base_url="http://localhost:11434",
        request_timeout=30.0,
        probe_timeout=5.0,
    )
    repo.add_model("ollama", model_id=model_id, display_name=None)
    _verify_models(
        repo,
        "ollama",
        [(model_id, frozenset({ModelCapability.CHAT}))],
    )
    repo.set_model_enabled("ollama", model_id, enabled=True)


def test_authenticated_user_without_membership_can_put_eligible_pair(
    auth_env,
) -> None:
    _seed_openrouter_chat()
    client, csrf = _login()
    saved = client.put(
        "/api/v1/me/preferences",
        json={"provider": "openrouter", "model": "openai/sql-chat"},
        headers={"X-CSRF-Token": csrf},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "provider": "openrouter",
        "model": "openai/sql-chat",
        "usable": True,
    }


def test_env_only_model_rejected_when_registry_authoritative(auth_env) -> None:
    _seed_openrouter_chat()
    client, csrf = _login()
    response = client.put(
        "/api/v1/me/preferences",
        json={"provider": "openrouter", "model": "env-only-model"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_preferences"


def test_ollama_arbitrary_model_rejected(auth_env) -> None:
    _seed_ollama_chat()
    client, csrf = _login()
    response = client.put(
        "/api/v1/me/preferences",
        json={"provider": "ollama", "model": "arbitrary-local"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_preferences"
    ok = client.put(
        "/api/v1/me/preferences",
        json={"provider": "ollama", "model": "llama3.2"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["usable"] is True


def test_disabled_model_makes_get_unusable(auth_env) -> None:
    _seed_openrouter_chat("openai/sql-chat")
    client, csrf = _login()
    saved = client.put(
        "/api/v1/me/preferences",
        json={"provider": "openrouter", "model": "openai/sql-chat"},
        headers={"X-CSRF-Token": csrf},
    )
    assert saved.status_code == 200, saved.text
    _repo().set_model_enabled("openrouter", "openai/sql-chat", enabled=False)
    got = client.get("/api/v1/me/preferences")
    assert got.status_code == 200, got.text
    assert got.json() == {
        "provider": "openrouter",
        "model": "openai/sql-chat",
        "usable": False,
    }


def test_embedding_only_and_unverified_rejected(auth_env) -> None:
    repo = _repo()
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        api_key="sk-prefs-eligibility",
        actor_user_id="usr_admin",
    )
    repo.add_model(
        "openrouter", model_id="openai/embed-only", display_name=None
    )
    _verify_models(
        repo,
        "openrouter",
        [("openai/embed-only", frozenset({ModelCapability.EMBEDDING}))],
    )
    repo.set_model_enabled("openrouter", "openai/embed-only", enabled=True)
    repo.add_model(
        "openrouter", model_id="vendor/unverified", display_name=None
    )
    # leave unverified (add_model default)
    repo.set_model_enabled("openrouter", "vendor/unverified", enabled=True)

    client, csrf = _login()
    embed = client.put(
        "/api/v1/me/preferences",
        json={"provider": "openrouter", "model": "openai/embed-only"},
        headers={"X-CSRF-Token": csrf},
    )
    assert embed.status_code == 422
    unverified = client.put(
        "/api/v1/me/preferences",
        json={"provider": "openrouter", "model": "vendor/unverified"},
        headers={"X-CSRF-Token": csrf},
    )
    assert unverified.status_code == 422


def test_inactive_provider_and_zero_eligible_rejected(auth_env) -> None:
    _seed_openrouter_chat()
    _repo().disable_provider("openrouter")
    client, csrf = _login()
    response = client.put(
        "/api/v1/me/preferences",
        json={"provider": "openrouter", "model": "openai/sql-chat"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 422

    # Active provider with no eligible models (registry authoritative).
    clear_auth_store_cache()
    get_settings.cache_clear()


def test_zero_eligible_models_rejects_any_pair(auth_env) -> None:
    repo = _repo()
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        api_key="sk-prefs-eligibility",
        actor_user_id="usr_admin",
    )
    client, csrf = _login()
    response = client.put(
        "/api/v1/me/preferences",
        json={"provider": "openrouter", "model": "env-only-model"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 422


def test_registry_read_failure_is_503(auth_env, tmp_path: Path) -> None:
    """Corrupt catalog DB must yield 503, including builder construction failures."""
    catalog_path = tmp_path / "catalog.sqlite"
    catalog_path.write_bytes(b"not-a-sqlite-database")
    client, csrf = _login()
    response = client.put(
        "/api/v1/me/preferences",
        json={"provider": "openrouter", "model": "openai/sql-chat"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "preference_eligibility_unavailable"
    got = client.get("/api/v1/me/preferences")
    assert got.status_code == 503, got.text
    assert got.json()["code"] == "preference_eligibility_unavailable"


def test_non_canonical_provider_id_is_422(auth_env) -> None:
    _seed_openrouter_chat()
    client, csrf = _login()
    response = client.put(
        "/api/v1/me/preferences",
        json={"provider": "OpenRouter", "model": "openai/sql-chat"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_preferences"
