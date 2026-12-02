"""Composition wiring for provider-first System AI Settings (#465 UX)."""

from __future__ import annotations

from pathlib import Path

from application.errors import ConfigurationError
from application.runtime_settings import RuntimeSettingsDefaults
from infrastructure.config import Settings
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository


def _catalog_path(settings: Settings) -> Path:
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError("DOCUMENT_CATALOG_SQL_PATH is required")
    return path


def _require_crypto(settings: Settings) -> SecretCrypto:
    vault = settings.credential_vault
    if vault.master_key is None or vault.key_version is None:
        raise ConfigurationError("credential vault master key is required")
    return SecretCrypto(master_key=vault.master_key, key_version=vault.key_version)


def build_system_ai_providers_repository(
    settings: Settings,
) -> SqlSystemAiProvidersRepository:
    return SqlSystemAiProvidersRepository(
        _catalog_path(settings), crypto=_require_crypto(settings)
    )


def build_system_ai_providers_repository_readonly(
    settings: Settings,
) -> SqlSystemAiProvidersRepository:
    """Open the registry for reads; vault key is optional.

    Runtime resolution needs defaults/cards/models even when the master key is
    unset so a configured deployment cannot silently fall through to env.
    Secret-mutating writes still require a vault via the write factory.
    """
    vault = settings.credential_vault
    crypto = None
    if vault.master_key is not None and vault.key_version is not None:
        crypto = SecretCrypto(master_key=vault.master_key, key_version=vault.key_version)
    return SqlSystemAiProvidersRepository(_catalog_path(settings), crypto=crypto)


def try_overlay_defaults_from_providers(
    defaults: RuntimeSettingsDefaults,
    settings: Settings,
) -> RuntimeSettingsDefaults:
    """Map configured provider models/defaults into pure runtime catalog defaults.

    When any System AI provider row exists, the registry is authoritative: env
    model lists must not be retained as a silent allowlist fallback (#36).
    """
    try:
        if settings.document_catalog.sql_path is None:
            return defaults
        # Prefer readonly so overlay works without a vault key when only reads
        # are needed; fall back to write factory when crypto is configured.
        vault = settings.credential_vault
        if vault.master_key is not None and vault.key_version is not None:
            repo = build_system_ai_providers_repository(settings)
        else:
            repo = build_system_ai_providers_repository_readonly(settings)
        cards = repo.list_provider_cards()
        if not cards:
            return defaults
        ai_defaults = repo.get_defaults()
        provider = defaults.provider
        openrouter_models: tuple[str, ...] = ()
        openrouter_default: str | None = None
        ollama_base = defaults.ollama_default_base_url
        ollama_model: str | None = None

        openrouter = next((c for c in cards if c.provider == "openrouter"), None)
        ollama = next((c for c in cards if c.provider == "ollama"), None)
        if openrouter is not None and openrouter.status == "active":
            openrouter_models = tuple(
                m.model_id
                for m in repo.list_eligible_default_models(
                    "openrouter", purpose="chat"
                )
            )
        if ollama is not None and ollama.status == "active":
            if ollama.base_url:
                ollama_base = ollama.base_url
            ollama_chat_ids = tuple(
                m.model_id
                for m in repo.list_eligible_default_models(
                    "ollama", purpose="chat"
                )
            )
        else:
            ollama_chat_ids = ()

        # Unfit stored defaults must not drive runtime processing (#533).
        if not ai_defaults.configuration_requires_attention:
            if (
                ollama is not None
                and ollama.status == "active"
                and ollama_chat_ids
                and ai_defaults.chat_provider == "ollama"
            ):
                ollama_model = ai_defaults.chat_model or ollama_chat_ids[0]

            if ai_defaults.chat_provider in {"openrouter", "ollama"}:
                provider = ai_defaults.chat_provider
            if (
                ai_defaults.chat_provider == "openrouter"
                and ai_defaults.chat_model
                and ai_defaults.chat_model in openrouter_models
            ):
                openrouter_default = ai_defaults.chat_model
            elif openrouter_models:
                openrouter_default = openrouter_models[0]

        return RuntimeSettingsDefaults(
            provider=provider,
            openrouter_models=openrouter_models,
            openrouter_default_model=openrouter_default,
            ollama_default_base_url=ollama_base,
            ollama_default_model=ollama_model,
            enabled_packs=defaults.enabled_packs,
            constraints=defaults.constraints,
        )
    except Exception:
        # Registry present but unreadable: do not fall through to env allowlists.
        return RuntimeSettingsDefaults(
            provider=defaults.provider,
            openrouter_models=(),
            openrouter_default_model=None,
            ollama_default_base_url=defaults.ollama_default_base_url,
            ollama_default_model=None,
            enabled_packs=defaults.enabled_packs,
            constraints=defaults.constraints,
        )
