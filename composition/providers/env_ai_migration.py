"""Settings-driven wiring for env → deployment AI migration (#466)."""

from __future__ import annotations

import os

from application.providers.migrate_env_ai import (
    EnvAiMigrationInput,
    MigrateEnvAiResult,
    MigrateEnvAiToDeployment,
)
from composition.providers.stores import build_deployment_credential_store
from composition.providers.system_ai_providers_wiring import (
    build_system_ai_providers_repository,
    build_system_ai_providers_repository_readonly,
)
from infrastructure.config import Settings


def _explicit_openrouter_embedding_model() -> str | None:
    """Migration-only: ignore Settings' hard-coded OPENROUTER_EMBEDDING_MODEL default."""
    raw = os.getenv("OPENROUTER_EMBEDDING_MODEL")
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped or None


def _input_from_settings(settings: Settings) -> EnvAiMigrationInput:
    vault = settings.credential_vault
    vault_configured = (
        vault.master_key is not None and vault.key_version is not None
    )
    ollama_timeout = float(settings.ollama.timeout)
    return EnvAiMigrationInput(
        llm_provider=str(settings.provider),
        openrouter_api_key=settings.openrouter.api_key,
        openrouter_base_url=settings.openrouter.base_url,
        openrouter_timeout=float(settings.openrouter.timeout),
        openrouter_models=tuple(settings.openrouter.models),
        openrouter_model=settings.openrouter.model,
        openrouter_embedding_model=_explicit_openrouter_embedding_model(),
        ollama_base_url=settings.ollama.base_url,
        ollama_timeout=ollama_timeout,
        # No dedicated probe setting yet — reuse ollama timeout (documented).
        ollama_probe_timeout=ollama_timeout,
        ollama_model=settings.ollama.model,
        vault_configured=vault_configured,
        openai_model=settings.openai.model,
        openai_embedding_model=settings.openai.embedding_model,
        anthropic_model=settings.anthropic.model,
        gemini_model=settings.gemini.model,
        gemini_embedding_model=settings.gemini.embedding_model,
    )


def migrate_env_ai_from_settings(settings: Settings) -> MigrateEnvAiResult:
    """Gap-fill env AI into the deployment Provider registry."""
    vault = settings.credential_vault
    if vault.master_key is not None and vault.key_version is not None:
        providers = build_system_ai_providers_repository(settings)
    else:
        providers = build_system_ai_providers_repository_readonly(settings)
    credentials = build_deployment_credential_store(settings)
    return MigrateEnvAiToDeployment(
        providers=providers,
        credentials=credentials,
    ).execute(_input_from_settings(settings))
