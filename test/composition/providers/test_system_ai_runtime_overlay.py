"""Composition maps System AI into pure GetRuntimeSettings defaults (#465)."""

from __future__ import annotations

import base64
from pathlib import Path

from application.providers.save_system_ai_settings import (
    SaveSystemAiSettings,
    SaveSystemAiSettingsRequest,
)
from composition.auth import build_auth_store, clear_auth_store_cache
from composition.container import build_runtime_settings, load_runtime_settings
from composition.providers.system_ai_settings import (
    overlay_runtime_defaults_with_system_ai,
)
from domain.providers.system_ai import SystemAiSettingsView
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_settings import SqlSystemAiSettingsRepository
from presentation.http.deps import get_settings


def test_overlay_keeps_env_when_unconfigured() -> None:
    from application.runtime_settings import RuntimeConstraints, RuntimeSettingsDefaults

    env = RuntimeSettingsDefaults(
        provider="openrouter",
        openrouter_models=("env-model",),
        openrouter_default_model="env-model",
        ollama_default_base_url="http://127.0.0.1:11434",
        ollama_default_model="env-ollama",
        enabled_packs=(),
        constraints=RuntimeConstraints(1, 1, (".txt",)),
    )
    view = SystemAiSettingsView(
        configured=False,
        primary_provider=None,
        provider_base_url=None,
        default_chat_model=None,
        allowed_chat_models=(),
        embedding_model=None,
        provider_timeout=None,
        ollama_base_url=None,
        ollama_default_model=None,
        ollama_timeout=None,
        ollama_probe_timeout=None,
        openrouter_credential_status="missing",
        openrouter_credential_key_hint=None,
    )
    assert overlay_runtime_defaults_with_system_ai(env, view) == env


def test_build_runtime_settings_overrides_env_from_system_sql(
    tmp_path: Path, monkeypatch
) -> None:
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_a")
    monkeypatch.setenv(
        "WORKSPACE_CREDENTIAL_MASTER_KEY",
        base64.b64encode(b"\x66" * 32).decode(),
    )
    monkeypatch.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", "1")
    monkeypatch.setenv("OPENROUTER_MODELS", "env-only-model")
    monkeypatch.setenv("OPENROUTER_MODEL", "env-only-model")
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("DOMAIN_TOOL_PACKS", "")

    catalog = tmp_path / "catalog.sqlite"
    crypto = SecretCrypto(master_key=b"\x66" * 32, key_version=1)
    SaveSystemAiSettings(
        repository=SqlSystemAiSettingsRepository(catalog, crypto=crypto)
    ).execute(
        SaveSystemAiSettingsRequest(
            primary_provider="openrouter",
            provider_base_url="https://openrouter.ai/api/v1",
            default_chat_model="sql-default",
            allowed_chat_models=("sql-default", "sql-alt"),
            embedding_model="sql-embed",
            provider_timeout=30.0,
            ollama_base_url=None,
            ollama_default_model=None,
            ollama_timeout=None,
            ollama_probe_timeout=None,
            openrouter_api_key="sk-overlay-secret-value",
            actor_user_id="usr_admin",
        )
    )

    settings = load_runtime_settings()
    catalog_a = build_runtime_settings(settings).execute()
    catalog_b = build_runtime_settings(settings).execute()
    assert catalog_a.openrouter.models == ("sql-default", "sql-alt")
    assert catalog_a.openrouter.default_model == "sql-default"
    assert catalog_a == catalog_b
    dumped = repr(catalog_a)
    assert "sk-overlay-secret-value" not in dumped
    assert "credential_id" not in dumped
    assert "key_hint" not in dumped

    clear_auth_store_cache()
    get_settings.cache_clear()
