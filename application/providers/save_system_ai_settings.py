"""Atomic System AI Settings get/save use cases (#465)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from domain.providers.errors import ProfileCredentialError, ProfileValidationError
from domain.providers.ports import SystemAiSettingsRepository
from domain.providers.profiles import validate_base_url
from domain.providers.system_ai import (
    SYSTEM_AI_V1_PRIMARY_PROVIDERS,
    SystemAiSettingsView,
)

__all__ = [
    "GetSystemAiSettings",
    "SaveSystemAiSettings",
    "SaveSystemAiSettingsRequest",
]


@dataclass(frozen=True, slots=True)
class SaveSystemAiSettingsRequest:
    primary_provider: str
    provider_base_url: str | None
    default_chat_model: str
    allowed_chat_models: Sequence[str]
    embedding_model: str
    provider_timeout: float
    ollama_base_url: str | None
    ollama_default_model: str | None
    ollama_timeout: float | None
    ollama_probe_timeout: float | None
    openrouter_api_key: str | None
    actor_user_id: str


class GetSystemAiSettings:
    """Return the singleton safe System AI Settings view."""

    def __init__(self, *, repository: SystemAiSettingsRepository) -> None:
        self._repository = repository

    def execute(self) -> SystemAiSettingsView:
        return self._repository.get_view()


class SaveSystemAiSettings:
    """Validate non-secret fields, then atomically persist credential + config."""

    def __init__(self, *, repository: SystemAiSettingsRepository) -> None:
        self._repository = repository

    def execute(self, request: SaveSystemAiSettingsRequest) -> SystemAiSettingsView:
        provider = _require_v1_provider(request.primary_provider)
        ollama_base = _normalize_optional_str(request.ollama_base_url)
        ollama_model = _normalize_optional_str(request.ollama_default_model)
        provider_base_url = request.provider_base_url
        if provider == "ollama":
            if ollama_base is None and (
                provider_base_url is None
                or (isinstance(provider_base_url, str) and not provider_base_url.strip())
            ):
                raise ProfileValidationError("ollama_base_url is required")
            if ollama_model is None:
                raise ProfileValidationError("ollama_default_model is required")
            if provider_base_url is None or (
                isinstance(provider_base_url, str) and not provider_base_url.strip()
            ):
                provider_base_url = ollama_base
        base_url = validate_base_url(provider, provider_base_url)
        if provider == "ollama" and ollama_base is None:
            ollama_base = base_url
        default_chat = _require_token(
            request.default_chat_model, field="default_chat_model"
        )
        embedding = _require_token(request.embedding_model, field="embedding_model")
        allowed = _normalize_allowed(request.allowed_chat_models, default_chat)
        timeout = _require_timeout(request.provider_timeout)
        actor = _require_token(request.actor_user_id, field="actor_user_id")
        openrouter_key = _normalize_optional_secret(request.openrouter_api_key)

        return self._repository.save(
            primary_provider=provider,
            provider_base_url=base_url,
            default_chat_model=default_chat,
            allowed_chat_models=allowed,
            embedding_model=embedding,
            provider_timeout=timeout,
            ollama_base_url=ollama_base,
            ollama_default_model=ollama_model,
            ollama_timeout=request.ollama_timeout,
            ollama_probe_timeout=request.ollama_probe_timeout,
            openrouter_api_key=openrouter_key,
            actor_user_id=actor,
        )


def _require_v1_provider(provider: str) -> str:
    raw = provider.strip() if isinstance(provider, str) else ""
    if not raw:
        raise ProfileValidationError("provider is required")
    known = raw.lower()
    if known not in SYSTEM_AI_V1_PRIMARY_PROVIDERS:
        raise ProfileValidationError("provider is not supported")
    return known


def _require_token(raw: object, *, field: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ProfileValidationError(f"{field} is required")
    return raw.strip()


def _normalize_optional_str(raw: str | None) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip()


def _normalize_optional_secret(raw: str | None) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ProfileCredentialError("openrouter_api_key is invalid")
    value = raw.strip()
    if not value:
        return None
    return value


def _normalize_allowed(raw: Sequence[str], default_chat: str) -> tuple[str, ...]:
    if raw is None:
        return (default_chat,)
    values = tuple(
        item.strip() for item in raw if isinstance(item, str) and item.strip()
    )
    if not values:
        raise ProfileValidationError("allowed_chat_models is required")
    if default_chat not in values:
        raise ProfileValidationError(
            "default_chat_model must be in allowed_chat_models"
        )
    return values


def _require_timeout(value: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ProfileValidationError("provider_timeout is invalid")
    number = float(value)
    if number <= 0:
        raise ProfileValidationError("provider_timeout is invalid")
    return number
