"""Get and upsert deployment System AI configuration (#520)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from domain.providers.capabilities import capabilities_for
from domain.providers.credentials import CredentialStatus
from domain.providers.errors import ProfileCredentialError, ProfileValidationError
from domain.providers.ports import DeploymentCredentialStore, SystemAiConfigurationStore
from domain.providers.profiles import is_credentialless_provider, validate_base_url
from domain.providers.system_ai import SystemAiConfiguration, SystemAiConfigurationView

__all__ = [
    "GetSystemAiConfiguration",
    "UpsertSystemAiConfiguration",
    "UpsertSystemAiConfigurationRequest",
]


@dataclass(frozen=True, slots=True)
class UpsertSystemAiConfigurationRequest:
    primary_provider: str
    provider_base_url: str | None
    credential_id: str | None
    default_chat_model: str
    allowed_chat_models: Sequence[str]
    embedding_model: str
    provider_timeout: float
    ollama_base_url: str | None
    ollama_default_model: str | None
    ollama_timeout: float | None
    ollama_probe_timeout: float | None


class GetSystemAiConfiguration:
    """Return configuration with safe credential hint from the credential store."""

    def __init__(
        self,
        *,
        config_store: SystemAiConfigurationStore,
        credential_store: DeploymentCredentialStore,
    ) -> None:
        self._config_store = config_store
        self._credential_store = credential_store

    def execute(self) -> SystemAiConfigurationView | None:
        configuration = self._config_store.get()
        if configuration is None:
            return None
        hint: str | None = None
        if configuration.credential_id is not None:
            credential = self._credential_store.get(configuration.credential_id)
            if credential is not None:
                hint = credential.key_hint
        return SystemAiConfigurationView(
            configuration=configuration,
            credential_key_hint=hint,
        )


class UpsertSystemAiConfiguration:
    """Persist general System AI configuration with cross-store credential checks."""

    def __init__(
        self,
        *,
        config_store: SystemAiConfigurationStore,
        credential_store: DeploymentCredentialStore,
    ) -> None:
        self._config_store = config_store
        self._credential_store = credential_store

    def execute(
        self, request: UpsertSystemAiConfigurationRequest
    ) -> SystemAiConfiguration:
        provider = _require_provider(request.primary_provider)
        base_url = validate_base_url(provider, request.provider_base_url)
        default_chat = _require_token(request.default_chat_model, field="default_chat_model")
        embedding = _require_token(request.embedding_model, field="embedding_model")
        allowed = _normalize_allowed(request.allowed_chat_models, default_chat)
        timeout = _require_timeout(request.provider_timeout)
        credential_id = _normalize_optional_id(request.credential_id)

        if is_credentialless_provider(provider):
            if credential_id is not None:
                raise ProfileCredentialError(
                    "credential must be omitted for credentialless provider"
                )
        else:
            if credential_id is None:
                raise ProfileCredentialError("credential_id is required")
            credential = self._credential_store.get(credential_id)
            if credential is None:
                raise ProfileCredentialError("credential not found")
            if credential.status != CredentialStatus.ACTIVE:
                raise ProfileCredentialError("credential is not active")
            if credential.provider != provider:
                raise ProfileCredentialError("credential provider mismatch")

        # Embedding uses OpenRouter in v1; ensure an active OpenRouter credential exists
        # when embedding is configured (runtime materialization: #521).
        openrouter = self._credential_store.get_active("openrouter")
        if openrouter is None:
            raise ProfileCredentialError(
                "active openrouter credential is required for embedding"
            )

        return self._config_store.upsert(
            primary_provider=provider,
            provider_base_url=base_url,
            credential_id=credential_id,
            default_chat_model=default_chat,
            allowed_chat_models=allowed,
            embedding_model=embedding,
            provider_timeout=timeout,
            ollama_base_url=_normalize_optional_str(request.ollama_base_url),
            ollama_default_model=_normalize_optional_str(request.ollama_default_model),
            ollama_timeout=request.ollama_timeout,
            ollama_probe_timeout=request.ollama_probe_timeout,
        )


def _require_provider(provider: str) -> str:
    raw = provider.strip() if isinstance(provider, str) else ""
    if not raw:
        raise ProfileValidationError("provider is required")
    try:
        capabilities_for(raw)
    except Exception as error:
        raise ProfileValidationError("provider is not supported") from error
    return raw.lower()


def _require_token(raw: object, *, field: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ProfileValidationError(f"{field} is required")
    return raw.strip()


def _normalize_optional_id(raw: str | None) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip()


def _normalize_optional_str(raw: str | None) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip()


def _normalize_allowed(raw: Sequence[str], default_chat: str) -> tuple[str, ...]:
    if raw is None:
        return (default_chat,)
    values = tuple(item.strip() for item in raw if isinstance(item, str) and item.strip())
    if not values:
        raise ProfileValidationError("allowed_chat_models is required")
    if default_chat not in values:
        raise ProfileValidationError("default_chat_model must be in allowed_chat_models")
    return values


def _require_timeout(value: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ProfileValidationError("provider_timeout is invalid")
    number = float(value)
    if number <= 0:
        raise ProfileValidationError("provider_timeout is invalid")
    return number
