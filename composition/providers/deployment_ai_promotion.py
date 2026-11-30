"""Settings-driven wiring for offline deployment AI promotion (#520)."""

from __future__ import annotations

from pathlib import Path

from application.errors import ConfigurationError
from application.providers.promote_deployment_ai import PromoteDeploymentAi
from composition.providers.deployment_ai_readiness import ambiguous_legacy_workspaces
from domain.providers.promotion import (
    PromoteDeploymentAiResult,
    PromotionSettingsDefaults,
)
from infrastructure.config import Settings
from infrastructure.providers.promote_deployment_ai_repo import (
    SqlDeploymentAiPromotionRepository,
)
from infrastructure.providers.secret_crypto import SecretCrypto


def _defaults_from_settings(settings: Settings) -> PromotionSettingsDefaults:
    ollama_timeout = float(settings.ollama.timeout)
    return PromotionSettingsDefaults(
        provider_timeout_by_provider={
            "openrouter": float(settings.openrouter.timeout),
            "ollama": ollama_timeout,
            "openai": float(settings.openai.timeout),
            "anthropic": float(settings.anthropic.timeout),
            "gemini": float(settings.gemini.timeout),
        },
        ollama_base_url=settings.ollama.base_url,
        ollama_default_model=settings.ollama.model,
        ollama_timeout=ollama_timeout,
        # No dedicated probe setting yet — reuse ollama timeout (documented).
        ollama_probe_timeout=ollama_timeout,
    )


def _catalog_path(settings: Settings) -> Path:
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError("DOCUMENT_CATALOG_SQL_PATH is required")
    return path


def _optional_crypto(settings: Settings) -> SecretCrypto | None:
    vault = settings.credential_vault
    if vault.master_key is None or vault.key_version is None:
        return None
    return SecretCrypto(master_key=vault.master_key, key_version=vault.key_version)


def promote_from_settings(
    settings: Settings,
    *,
    from_workspace: str | None,
) -> PromoteDeploymentAiResult:
    """Run promotion using settings-derived crypto, path, and defaults.

    The vault key is optional here: promotion needs it only when there are
    legacy credentials to decrypt.
    """
    repository = SqlDeploymentAiPromotionRepository(
        _catalog_path(settings), crypto=_optional_crypto(settings)
    )
    return PromoteDeploymentAi(repository=repository).execute(
        from_workspace=from_workspace,
        defaults=_defaults_from_settings(settings),
    )


def legacy_workspaces_from_settings(settings: Settings) -> tuple[str, ...]:
    """Return sorted workspace ids that have legacy AI rows."""
    return ambiguous_legacy_workspaces(_catalog_path(settings))
