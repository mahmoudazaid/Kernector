"""Composition wiring for AI connection detect / update / rediscover (#465)."""

from __future__ import annotations

from application.providers.detect_ai_connection import (
    DetectAndCreateAiConnection,
    DetectAndUpdateAiConnection,
    RediscoverProviderModels,
)
from composition.providers.system_ai_providers_wiring import (
    build_system_ai_providers_repository,
)
from infrastructure.config import Settings


def _resolve_api_key(settings: Settings):
    repository = build_system_ai_providers_repository(settings)

    def resolve(provider: str) -> str | None:
        try:
            return repository.reveal_active_secret(provider)
        except Exception:
            return None

    return resolve


def _catalog_refresh(settings: Settings):
    from composition.providers.catalog_wiring import (
        build_refresh_provider_model_catalog,
    )

    return build_refresh_provider_model_catalog(settings)


def build_detect_and_create_ai_connection(
    settings: Settings,
) -> DetectAndCreateAiConnection:
    from infrastructure.llm.ai_connection_probes import (
        AiConnectionDetector,
        AiConnectionDiscoverer,
    )

    return DetectAndCreateAiConnection(
        repository=build_system_ai_providers_repository(settings),
        detector=AiConnectionDetector(),
        discoverer=AiConnectionDiscoverer(),
        catalog_refresh=_catalog_refresh(settings),
    )


def build_detect_and_update_ai_connection(
    settings: Settings,
) -> DetectAndUpdateAiConnection:
    from infrastructure.llm.ai_connection_probes import (
        AiConnectionDetector,
        AiConnectionDiscoverer,
    )

    return DetectAndUpdateAiConnection(
        repository=build_system_ai_providers_repository(settings),
        detector=AiConnectionDetector(),
        discoverer=AiConnectionDiscoverer(),
        resolve_api_key=_resolve_api_key(settings),
        catalog_refresh=_catalog_refresh(settings),
    )


def build_rediscover_provider_models(settings: Settings) -> RediscoverProviderModels:
    from infrastructure.llm.ai_connection_probes import AiConnectionDiscoverer

    return RediscoverProviderModels(
        repository=build_system_ai_providers_repository(settings),
        discoverer=AiConnectionDiscoverer(),
        resolve_api_key=_resolve_api_key(settings),
        catalog_refresh=_catalog_refresh(settings),
    )
