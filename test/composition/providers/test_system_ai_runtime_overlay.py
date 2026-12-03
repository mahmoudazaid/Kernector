"""Composition maps provider-first System AI into GetRuntimeSettings (#465 UX)."""

from __future__ import annotations

import base64
from pathlib import Path

from composition.auth import clear_auth_store_cache
from composition.container import build_runtime_settings, load_runtime_settings
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository
from presentation.http.deps import get_settings


def test_build_runtime_settings_overrides_env_from_provider_sql(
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
    repo = SqlSystemAiProvidersRepository(catalog, crypto=crypto)
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=30.0,
        api_key="sk-overlay-secret-value",
        actor_user_id="usr_admin",
    )
    from domain.providers.model_capabilities import ModelCapability
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    seed_catalog_models(
        repo,
        "openrouter",
        [
            ("openai/sql-default", frozenset({ModelCapability.CHAT})),
            ("openai/sql-alt", frozenset({ModelCapability.CHAT})),
        ],
        enabled=True,
    )
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/sql-default",
        embedding_provider=None,
        embedding_model=None,
    )

    settings = load_runtime_settings()
    catalog_a = build_runtime_settings(settings).execute()
    catalog_b = build_runtime_settings(settings).execute()
    assert set(catalog_a.openrouter.models) == {
        "openai/sql-default",
        "openai/sql-alt",
    }
    assert catalog_a.openrouter.default_model == "openai/sql-default"
    assert catalog_a == catalog_b
    dumped = repr(catalog_a)
    assert "sk-overlay-secret-value" not in dumped
    assert "credential_id" not in dumped
    assert "key_hint" not in dumped

    clear_auth_store_cache()
    get_settings.cache_clear()


def test_overlay_skips_defaults_when_configuration_requires_attention(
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
    repo = SqlSystemAiProvidersRepository(catalog, crypto=crypto)
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=30.0,
        api_key="sk-overlay-secret-value",
        actor_user_id="usr_admin",
    )
    from domain.providers.model_capabilities import ModelCapability
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    seed_catalog_models(
        repo,
        "openrouter",
        [
            ("openai/sql-default", frozenset({ModelCapability.CHAT})),
            ("openai/sql-alt", frozenset({ModelCapability.CHAT})),
        ],
        enabled=True,
    )
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/sql-default",
        embedding_provider=None,
        embedding_model=None,
    )
    from domain.providers.catalog_policy import OPENROUTER_CATALOG_POLICY
    from domain.providers.model_capabilities import ProviderModelDescriptor

    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=(
            ProviderModelDescriptor(
                provider_id="openrouter",
                model_id="openai/sql-alt",
                display_name="openai/sql-alt",
                capabilities=frozenset({ModelCapability.CHAT}),
                capability_status="verified",
                source="openrouter:models",
            ),
        ),
        verified_at="2026-03-20T00:00:00+00:00",
        expected=fingerprint,
        policy=OPENROUTER_CATALOG_POLICY,
    )
    assert repo.get_defaults().configuration_requires_attention is True

    settings = load_runtime_settings()
    runtime = build_runtime_settings(settings).execute()
    assert set(runtime.openrouter.models) == {"openai/sql-alt"}
    # Registry authoritative: unfit stored defaults must not fall back to env (#36).
    assert runtime.openrouter.default_model is None

    clear_auth_store_cache()
    get_settings.cache_clear()
