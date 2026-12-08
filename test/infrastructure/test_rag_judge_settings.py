"""Judge readiness is Settings-only; completion kwargs are temperature-only (#577)."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrastructure.config import (
    judge_complete_kwargs,
    judge_config_ready,
    live_answer_config_ready,
    load_settings,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setattr("infrastructure.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_BASE_URL", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    monkeypatch.delenv("OPENROUTER_REWRITE_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("RAG_JUDGE_PROVIDER", raising=False)
    monkeypatch.delenv("RAG_JUDGE_MODEL", raising=False)
    monkeypatch.delenv("RAG_JUDGE_BASE_URL", raising=False)
    monkeypatch.delenv("RAG_JUDGE_SEED", raising=False)
    monkeypatch.delenv("HTTP_CORS_ORIGINS", raising=False)
    return monkeypatch


def test_env_only_judge_is_not_ready(env: pytest.MonkeyPatch) -> None:
    """Legacy RAG_JUDGE_* alone never marks Judge ready (#577)."""
    env.setenv("LLM_PROVIDER", "openrouter")
    env.setenv("OPENROUTER_API_KEY", "sk-answer")
    env.setenv("OPENROUTER_MODEL", "answer-model")
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "judge-model")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    settings = load_settings()
    assert settings.provider == "openrouter"
    assert judge_config_ready(settings) is False


def test_judge_complete_kwargs_are_temperature_only(env: pytest.MonkeyPatch) -> None:
    env.setenv("RAG_JUDGE_SEED", "7")
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "judge-model")
    env.setenv("OPENROUTER_API_KEY", "sk")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    settings = load_settings()
    assert judge_complete_kwargs(settings) == {"temperature": 0}
    assert judge_complete_kwargs(settings, provider="openrouter") == {"temperature": 0}
    assert judge_complete_kwargs(settings, provider="ollama") == {"temperature": 0}


def test_live_answer_ready_is_provider_aware(env: pytest.MonkeyPatch) -> None:
    env.setenv("LLM_PROVIDER", "openrouter")
    env.setenv("OPENROUTER_API_KEY", "sk")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    env.setenv("OPENROUTER_MODEL", "answer-model")
    assert live_answer_config_ready(load_settings()) is True
    env.delenv("OPENROUTER_MODEL")
    assert live_answer_config_ready(load_settings()) is False


def test_chroma_default_is_unchanged(env: pytest.MonkeyPatch) -> None:
    assert load_settings().chroma.persist_path == PROJECT_ROOT / "data" / "chroma"


def test_judge_config_ready_settings_only_matrix(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Eligible Settings → ready; env alone / ineligible Settings → not ready (#577)."""
    import base64

    from domain.providers.model_capabilities import ModelCapability
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_system_ai_providers import (
        SqlSystemAiProvidersRepository,
    )
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    catalog = tmp_path / "catalog.sqlite"
    env.setenv("DOCUMENT_CATALOG_SQL_PATH", str(catalog))
    env.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_judge")
    env.setenv(
        "WORKSPACE_CREDENTIAL_MASTER_KEY",
        base64.b64encode(b"\x55" * 32).decode(),
    )
    env.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", "1")

    assert judge_config_ready(load_settings()) is False

    # Env-only → not ready
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "openai/gpt-4o-mini")
    env.setenv("OPENROUTER_API_KEY", "sk-judge")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    assert judge_config_ready(load_settings()) is False

    env.delenv("RAG_JUDGE_PROVIDER")
    env.delenv("RAG_JUDGE_MODEL")

    settings = load_settings()
    repo = SqlSystemAiProvidersRepository(
        catalog,
        crypto=SecretCrypto(
            master_key=settings.credential_vault.master_key,
            key_version=settings.credential_vault.key_version,
        ),
    )
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="sk-settings",
        actor_user_id="usr_admin",
    )
    seed_catalog_models(
        repo,
        "openrouter",
        [
            ("openai/gpt-4o-mini", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
        enabled=True,
    )
    repo.save_defaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
        judge_update=("openrouter", "openai/gpt-4o-mini"),
    )
    assert judge_config_ready(load_settings()) is True

    import sqlite3

    connection = sqlite3.connect(catalog)
    try:
        connection.execute(
            "UPDATE deployment_ai_provider_models SET enabled = 0 "
            "WHERE provider = ? AND model_id = ?",
            ("openrouter", "openai/gpt-4o-mini"),
        )
        connection.commit()
    finally:
        connection.close()
    assert judge_config_ready(load_settings()) is False

    # Ineligible Settings + decoy env → still not ready
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "openai/gpt-4o-mini")
    assert judge_config_ready(load_settings()) is False
