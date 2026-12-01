"""Composition wiring for provider model catalog refresh (#533)."""

from __future__ import annotations

from application.providers.refresh_provider_model_catalog import (
    RefreshProviderModelCatalog,
)
from composition.providers.catalog_registry import CatalogAdapterRegistry
from composition.providers.system_ai_providers_wiring import (
    _catalog_path,
    _require_crypto,
    build_system_ai_providers_repository,
)
from infrastructure.config import Settings
from infrastructure.providers.openrouter_model_catalog import OpenRouterModelCatalog
from infrastructure.providers.sql_deployment_reveal import (
    SqlDeploymentCredentialSecretReveal,
)
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore


def build_catalog_adapter_registry() -> CatalogAdapterRegistry:
    """Register catalog adapters by provider_id (OpenRouter reference only)."""
    return CatalogAdapterRegistry(
        {
            "openrouter": OpenRouterModelCatalog(),
        }
    )


def build_refresh_provider_model_catalog(
    settings: Settings,
) -> RefreshProviderModelCatalog:
    repository = build_system_ai_providers_repository(settings)
    path = _catalog_path(settings)
    crypto = _require_crypto(settings)
    store = SqlDeploymentCredentialStore(path, crypto=crypto)
    reveal = SqlDeploymentCredentialSecretReveal(path, crypto=crypto)

    def resolve_api_key(provider_id: str) -> str | None:
        active = store.get_active(provider_id)
        if active is None:
            return None
        return reveal.reveal_credential(
            active.credential_id, expected_provider=provider_id
        )

    return RefreshProviderModelCatalog(
        repository=repository,
        registry=build_catalog_adapter_registry(),
        resolve_api_key=resolve_api_key,
        # Temporary Ollama path: none registered → UnknownCatalogAdapterError
        # until the Ollama catalog adapter ticket lands.
        legacy_fallback=None,
    )
