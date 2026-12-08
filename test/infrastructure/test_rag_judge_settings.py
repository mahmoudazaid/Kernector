"""Independent RAG_JUDGE_* settings never default from LLM_PROVIDER."""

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


def test_judge_settings_are_independent_of_llm_provider(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("LLM_PROVIDER", "openrouter")
    env.setenv("OPENROUTER_API_KEY", "sk-answer")
    env.setenv("OPENROUTER_MODEL", "answer-model")
    settings = load_settings()
    assert settings.provider == "openrouter"
    assert settings.rag_judge.provider is None
    assert settings.rag_judge.model is None
    assert judge_config_ready(settings) is False


def test_ollama_judge_ready_without_openrouter_key(env: pytest.MonkeyPatch) -> None:
    env.setenv("LLM_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_PROVIDER", "ollama")
    env.setenv("RAG_JUDGE_MODEL", "llama3")
    env.setenv("RAG_JUDGE_BASE_URL", "http://127.0.0.1:11434")
    settings = load_settings()
    assert judge_config_ready(settings) is True
    assert settings.openrouter.api_key is None


def test_openrouter_judge_requires_key_and_model(env: pytest.MonkeyPatch) -> None:
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "judge-model")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    assert judge_config_ready(load_settings()) is False
    env.setenv("OPENROUTER_API_KEY", "sk-judge")
    assert judge_config_ready(load_settings()) is True


def test_invalid_judge_provider_is_rejected(env: pytest.MonkeyPatch) -> None:
    env.setenv("RAG_JUDGE_PROVIDER", "openai")
    with pytest.raises(ValueError, match="RAG_JUDGE_PROVIDER"):
        load_settings()


def test_seed_applied_only_for_openrouter(env: pytest.MonkeyPatch) -> None:
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "judge-model")
    env.setenv("RAG_JUDGE_SEED", "7")
    env.setenv("OPENROUTER_API_KEY", "sk")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    settings = load_settings()
    kwargs, applied = judge_complete_kwargs(settings)
    assert kwargs == {"temperature": 0, "seed": 7}
    assert applied == 7

    env.setenv("RAG_JUDGE_PROVIDER", "ollama")
    env.setenv("RAG_JUDGE_BASE_URL", "http://127.0.0.1:11434")
    settings = load_settings()
    kwargs, applied = judge_complete_kwargs(settings)
    assert kwargs == {"temperature": 0}
    assert applied is None


def test_seed_policy_follows_resolved_provider_not_env(
    env: pytest.MonkeyPatch,
) -> None:
    """Settings Judge provider wins over transitional RAG_JUDGE_PROVIDER (#576)."""
    env.setenv("RAG_JUDGE_SEED", "42")
    # No env provider: seed still applies when resolved Settings provider allows it.
    settings = load_settings()
    kwargs, applied = judge_complete_kwargs(settings, provider="openrouter")
    assert kwargs == {"temperature": 0, "seed": 42}
    assert applied == 42

    # Env says openrouter but resolved Settings Judge is ollama → drop seed.
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "judge-model")
    env.setenv("OPENROUTER_API_KEY", "sk")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    settings = load_settings()
    kwargs, applied = judge_complete_kwargs(settings, provider="ollama")
    assert kwargs == {"temperature": 0}
    assert applied is None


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


def test_judge_config_ready_settings_or_env_matrix(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Settings OR env readiness; ineligible Settings alone is not ready (#576)."""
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

    # No Settings pair, no env → not ready
    assert judge_config_ready(load_settings()) is False

    # Env-only → ready
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "openai/gpt-4o-mini")
    env.setenv("OPENROUTER_API_KEY", "sk-judge")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    assert judge_config_ready(load_settings()) is True

    env.delenv("RAG_JUDGE_PROVIDER")
    env.delenv("RAG_JUDGE_MODEL")
    assert judge_config_ready(load_settings()) is False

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
    # Eligible Settings → ready without env
    assert judge_config_ready(load_settings()) is True

    # Force stored Judge ineligible (disabled model) without env → not ready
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

    # Ineligible Settings + env → ready via env leg
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "openai/gpt-4o-mini")
    assert judge_config_ready(load_settings()) is True
