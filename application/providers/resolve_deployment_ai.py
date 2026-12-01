"""Resolve effective AI configuration from deployment System AI (#521)."""

from __future__ import annotations

from collections.abc import Callable

from application.providers.profiles import EnvAiFallbackView, map_env_fallback_profile
from domain.errors import UnsupportedProviderPurposeError, UnknownProviderError
from domain.providers.capabilities import Purpose
from domain.providers.credentials import CredentialStatus
from domain.providers.errors import (
    JudgePurposeUnavailableError,
    ProfileActivationError,
    ProfileCredentialError,
    ProfileNotFoundError,
    ProfileValidationError,
)
from domain.providers.gating import require_provider_purpose
from domain.providers.ports import DeploymentCredentialStore, SystemAiConfigurationStore
from domain.providers.profiles import (
    ResolvedAiProfile,
    is_credentialless_provider,
    validate_base_url,
    validate_credential_id,
    validate_model_id,
    validate_provider,
    validate_purpose,
)
from domain.providers.system_ai import SystemAiConfiguration

__all__ = [
    "ResolveDeploymentAiPurpose",
]


class ResolveDeploymentAiPurpose:
    """Map general SystemAiConfiguration to purpose profiles for every workspace."""

    def __init__(
        self,
        *,
        config_store: SystemAiConfigurationStore,
        credential_store: DeploymentCredentialStore,
        env_fallback_enabled: bool = False,
        env_fallback: EnvAiFallbackView | None = None,
        ensure_promotion_ready: Callable[[], None] | None = None,
    ) -> None:
        self._config_store = config_store
        self._credentials = credential_store
        self._env_fallback_enabled = env_fallback_enabled
        self._env_fallback = env_fallback
        self._ensure_promotion_ready = ensure_promotion_ready

    def execute(
        self, purpose: str, *, preferred_chat_model: str | None = None
    ) -> ResolvedAiProfile:
        known = validate_purpose(purpose)
        if known == "judge":
            raise JudgePurposeUnavailableError(
                "judge purpose is unavailable until purpose overrides are enabled"
            )
        if self._ensure_promotion_ready is not None:
            self._ensure_promotion_ready()

        configuration = self._config_store.get()
        if configuration is not None:
            return self._resolve_from_configuration(
                configuration, known, preferred_chat_model=preferred_chat_model
            )
        return self._resolve_from_env(known)

    def _resolve_from_configuration(
        self,
        configuration: SystemAiConfiguration,
        purpose: Purpose,
        *,
        preferred_chat_model: str | None,
    ) -> ResolvedAiProfile:
        if purpose in {"chat", "rewrite"}:
            return self._resolve_chat_selection(
                configuration, purpose=purpose, preferred_chat_model=preferred_chat_model
            )
        if purpose == "embedding":
            return self._resolve_embedding(configuration)
        raise JudgePurposeUnavailableError(
            "judge purpose is unavailable until purpose overrides are enabled"
        )

    def _resolve_chat_selection(
        self,
        configuration: SystemAiConfiguration,
        *,
        purpose: Purpose,
        preferred_chat_model: str | None,
    ) -> ResolvedAiProfile:
        try:
            provider = validate_provider(configuration.primary_provider)
        except (UnknownProviderError, ProfileValidationError) as error:
            raise ProfileActivationError(
                "Provider does not support this purpose."
            ) from error
        try:
            require_provider_purpose(provider, "chat")
        except (UnknownProviderError, UnsupportedProviderPurposeError) as error:
            raise ProfileActivationError(
                "Provider does not support this purpose."
            ) from error

        allowed = _require_allowlist(configuration.allowed_chat_models)
        default_chat = _require_nonblank(
            configuration.default_chat_model, field="default_chat_model"
        )
        if default_chat not in allowed:
            raise ProfileValidationError(
                "default_chat_model must be in allowed_chat_models"
            )
        model_id = default_chat
        if preferred_chat_model is not None and str(preferred_chat_model).strip():
            preferred = str(preferred_chat_model).strip()
            if preferred not in allowed:
                raise ProfileValidationError(
                    "preferred chat model is not in allowed_chat_models"
                )
            model_id = preferred
        try:
            model_id = validate_model_id(model_id)
            base_url = validate_base_url(provider, configuration.provider_base_url)
        except ProfileValidationError as error:
            raise ProfileActivationError("profile is invalid") from error

        credential_id = _require_deployment_credential(
            self._credentials,
            provider=provider,
            credential_id=configuration.credential_id,
        )
        return ResolvedAiProfile(
            purpose=purpose,
            provider=provider,
            model_id=model_id,
            base_url=base_url,
            credential_id=credential_id,
            parameters={},
            source="sql",
        )

    def _resolve_embedding(
        self, configuration: SystemAiConfiguration
    ) -> ResolvedAiProfile:
        provider = "openrouter"
        try:
            require_provider_purpose(provider, "embedding")
        except (UnknownProviderError, UnsupportedProviderPurposeError) as error:
            raise ProfileActivationError(
                "Provider does not support this purpose."
            ) from error
        model_id = _require_nonblank(
            configuration.embedding_model, field="embedding_model"
        )
        try:
            model_id = validate_model_id(model_id)
            base_url = validate_base_url(provider, None)
        except ProfileValidationError as error:
            raise ProfileActivationError("profile is invalid") from error

        openrouter = self._credentials.get_active("openrouter")
        if openrouter is None:
            raise ProfileCredentialError(
                "active openrouter credential is required for embedding"
            )
        return ResolvedAiProfile(
            purpose="embedding",
            provider=provider,
            model_id=model_id,
            base_url=base_url,
            credential_id=openrouter.credential_id,
            parameters={},
            source="sql",
        )

    def _resolve_from_env(self, purpose: Purpose) -> ResolvedAiProfile:
        if not self._env_fallback_enabled or self._env_fallback is None:
            raise ProfileNotFoundError("profile not found")
        # v1: rewrite inherits chat env selection (not a separate rewrite profile).
        if purpose == "rewrite":
            chat = map_env_fallback_profile(self._env_fallback, "chat")
            return ResolvedAiProfile(
                purpose="rewrite",
                provider=chat.provider,
                model_id=chat.model_id,
                base_url=chat.base_url,
                credential_id=chat.credential_id,
                parameters=dict(chat.parameters),
                source=chat.source,
            )
        return map_env_fallback_profile(self._env_fallback, purpose)


def _require_nonblank(raw: object, *, field: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ProfileValidationError(f"{field} is required")
    return raw.strip()


def _require_allowlist(raw: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    values = tuple(
        item.strip() for item in raw if isinstance(item, str) and item.strip()
    )
    if not values:
        raise ProfileValidationError("allowed_chat_models is required")
    return values


def _require_deployment_credential(
    store: DeploymentCredentialStore,
    *,
    provider: str,
    credential_id: str | None,
) -> str | None:
    if is_credentialless_provider(provider):
        if credential_id is not None and str(credential_id).strip():
            raise ProfileCredentialError("credential is not allowed for provider")
        return None
    if credential_id is None or not str(credential_id).strip():
        raise ProfileCredentialError("credential is required")
    known_id = validate_credential_id(credential_id)
    meta = store.get(known_id)
    if meta is None:
        raise ProfileCredentialError("credential not found")
    if meta.status is not CredentialStatus.ACTIVE:
        raise ProfileCredentialError("credential is not active")
    if meta.provider != provider:
        raise ProfileCredentialError("credential provider mismatch")
    return known_id
