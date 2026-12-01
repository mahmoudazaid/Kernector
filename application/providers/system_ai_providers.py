"""Application use cases for System AI provider registry (#527)."""

from __future__ import annotations

from dataclasses import dataclass

from domain.providers.ports import SystemAiProvidersRepository
from domain.providers.system_ai_providers import (
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
)

__all__ = [
    "AddProviderModel",
    "DisableSystemAiProvider",
    "EnableSystemAiProvider",
    "GetSystemAiDefaults",
    "ListProviderModels",
    "ListSystemAiProviders",
    "RemoveProviderModel",
    "RevokeSystemAiProvider",
    "RotateSystemAiProviderKey",
    "SaveSystemAiDefaults",
    "SetProviderModelEnabled",
    "UpsertOllamaProvider",
    "UpsertOpenRouterProvider",
]


@dataclass(frozen=True, slots=True)
class UpsertOpenRouterProviderRequest:
    base_url: str | None
    request_timeout: float
    api_key: str | None
    actor_user_id: str


@dataclass(frozen=True, slots=True)
class UpsertOllamaProviderRequest:
    base_url: str | None
    request_timeout: float
    probe_timeout: float | None


@dataclass(frozen=True, slots=True)
class AddProviderModelRequest:
    model_id: str
    display_name: str | None = None
    supports_chat: bool = True
    supports_embedding: bool = False


@dataclass(frozen=True, slots=True)
class SaveSystemAiDefaultsRequest:
    chat_provider: str | None
    chat_model: str | None
    embedding_provider: str | None
    embedding_model: str | None


class ListSystemAiProviders:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self) -> tuple[ProviderCardView, ...]:
        return self._repository.list_provider_cards()


class UpsertOpenRouterProvider:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self, request: UpsertOpenRouterProviderRequest) -> ProviderCardView:
        return self._repository.upsert_openrouter(
            base_url=request.base_url,
            request_timeout=request.request_timeout,
            api_key=request.api_key,
            actor_user_id=request.actor_user_id,
        )


class UpsertOllamaProvider:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self, request: UpsertOllamaProviderRequest) -> ProviderCardView:
        return self._repository.upsert_ollama(
            base_url=request.base_url,
            request_timeout=request.request_timeout,
            probe_timeout=request.probe_timeout,
        )


class RotateSystemAiProviderKey:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(
        self, provider: str, *, api_key: str, actor_user_id: str
    ) -> ProviderCardView:
        return self._repository.rotate_provider_key(
            provider, api_key=api_key, actor_user_id=actor_user_id
        )


class DisableSystemAiProvider:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self, provider: str) -> ProviderCardView:
        return self._repository.disable_provider(provider)


class EnableSystemAiProvider:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self, provider: str) -> ProviderCardView:
        return self._repository.enable_provider(provider)


class RevokeSystemAiProvider:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self, provider: str) -> ProviderCardView:
        return self._repository.revoke_provider(provider)


class ListProviderModels:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self, provider: str) -> tuple[ProviderModelView, ...]:
        return self._repository.list_models(provider)


class AddProviderModel:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(
        self, provider: str, request: AddProviderModelRequest
    ) -> ProviderModelView:
        return self._repository.add_model(
            provider,
            model_id=request.model_id,
            display_name=request.display_name,
            supports_chat=request.supports_chat,
            supports_embedding=request.supports_embedding,
        )


class SetProviderModelEnabled:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(
        self, provider: str, model_id: str, *, enabled: bool
    ) -> ProviderModelView:
        return self._repository.set_model_enabled(
            provider, model_id, enabled=enabled
        )


class RemoveProviderModel:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self, provider: str, model_id: str) -> None:
        self._repository.remove_model(provider, model_id)


class GetSystemAiDefaults:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self) -> SystemAiDefaults:
        return self._repository.get_defaults()


class SaveSystemAiDefaults:
    def __init__(self, *, repository: SystemAiProvidersRepository) -> None:
        self._repository = repository

    def execute(self, request: SaveSystemAiDefaultsRequest) -> SystemAiDefaults:
        return self._repository.save_defaults(
            chat_provider=request.chat_provider,
            chat_model=request.chat_model,
            embedding_provider=request.embedding_provider,
            embedding_model=request.embedding_model,
        )
