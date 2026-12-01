"""Composition wiring for System AI Settings (#465)."""

from __future__ import annotations

from pathlib import Path

from application.errors import ConfigurationError
from application.providers.save_system_ai_settings import (
    GetSystemAiSettings,
    SaveSystemAiSettings,
)
from application.runtime_settings import RuntimeSettingsDefaults
from domain.providers.system_ai import SystemAiSettingsView
from infrastructure.config import Settings
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_settings import SqlSystemAiSettingsRepository

_RUNTIME_CATALOG_PROVIDERS = frozenset({"openrouter", "ollama"})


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


def build_system_ai_settings_repository(
    settings: Settings,
) -> SqlSystemAiSettingsRepository:
    """Build the atomic System AI Settings repository (requires vault)."""
    return SqlSystemAiSettingsRepository(
        _catalog_path(settings), crypto=_require_crypto(settings)
    )


def build_get_system_ai_settings(settings: Settings) -> GetSystemAiSettings:
    return GetSystemAiSettings(repository=build_system_ai_settings_repository(settings))


def build_save_system_ai_settings(settings: Settings) -> SaveSystemAiSettings:
    return SaveSystemAiSettings(
        repository=build_system_ai_settings_repository(settings)
    )


def try_get_system_ai_settings_view(
    settings: Settings,
) -> SystemAiSettingsView | None:
    """Return System AI view when catalog + vault are available; else None."""
    try:
        if settings.document_catalog.sql_path is None:
            return None
        vault = settings.credential_vault
        if vault.master_key is None or vault.key_version is None:
            return None
        return build_get_system_ai_settings(settings).execute()
    except Exception:
        return None


def overlay_runtime_defaults_with_system_ai(
    defaults: RuntimeSettingsDefaults,
    view: SystemAiSettingsView | None,
) -> RuntimeSettingsDefaults:
    """Apply safe System SQL configuration over env bootstrap defaults."""
    if view is None or not view.configured:
        return defaults
    provider = defaults.provider
    openrouter_models = defaults.openrouter_models
    openrouter_default = defaults.openrouter_default_model
    ollama_base = defaults.ollama_default_base_url
    ollama_model = defaults.ollama_default_model
    if view.primary_provider in _RUNTIME_CATALOG_PROVIDERS:
        provider = view.primary_provider
    if view.allowed_chat_models:
        openrouter_models = view.allowed_chat_models
    if view.default_chat_model:
        openrouter_default = view.default_chat_model
    if view.ollama_base_url:
        ollama_base = view.ollama_base_url
    if view.ollama_default_model:
        ollama_model = view.ollama_default_model
    return RuntimeSettingsDefaults(
        provider=provider,
        openrouter_models=openrouter_models,
        openrouter_default_model=openrouter_default,
        ollama_default_base_url=ollama_base,
        ollama_default_model=ollama_model,
        enabled_packs=defaults.enabled_packs,
        constraints=defaults.constraints,
    )
