"""Resolve effective AI configuration from the deployment provider registry (#521/#527/#531)."""

from __future__ import annotations

from collections.abc import Callable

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
from domain.providers.ports import DeploymentCredentialStore, SystemAiProvidersRepository
from domain.providers.profiles import (
    ResolvedAiProfile,
    is_credentialless_provider,
    validate_base_url,
    validate_model_id,
    validate_provider,
    validate_purpose,
)
from domain.providers.system_ai_providers import SystemAiDefaults

__all__ = [
    "ResolveDeploymentAiPurpose",
]


class ResolveDeploymentAiPurpose:
    """Map provider registry + AI defaults to purpose profiles for every workspace."""

    def __init__(
        self,
        *,
        providers: SystemAiProvidersRepository,
        credential_store: DeploymentCredentialStore,
        ensure_promotion_ready: Callable[[], None] | None = None,
    ) -> None:
        self._providers = providers
        self._credentials = credential_store
        self._ensure_promotion_ready = ensure_promotion_ready

    def execute(
        self, purpose: str, *, preferred_chat_model: str | None = None
    ) -> ResolvedAiProfile:
        known = validate_purpose(purpose)
        if self._ensure_promotion_ready is not None:
            self._ensure_promotion_ready()

        defaults = self._providers.get_defaults()
        if defaults.configuration_requires_attention:
            raise ProfileActivationError(
                "System AI configuration requires attention"
            )
        if known in {"chat", "rewrite"}:
            if defaults.chat_provider and defaults.chat_model:
                return self._resolve_chat_from_registry(
                    defaults, known, preferred_chat_model=preferred_chat_model
                )
            # #531: System AI Defaults are the sole source — no env fallback.
            raise ProfileNotFoundError("profile not found")
        if known == "embedding":
            if defaults.embedding_provider and defaults.embedding_model:
                return self._resolve_embedding_from_registry(defaults)
            raise ProfileNotFoundError("profile not found")
        if known == "judge":
            if defaults.judge_provider and defaults.judge_model:
                return self._resolve_judge_from_registry(defaults)
            raise ProfileNotFoundError(
                "Configure the default Judge in System AI Settings before using "
                "the judge purpose."
            )
        raise JudgePurposeUnavailableError(
            "Configure the default Judge in System AI Settings before using "
            "the judge purpose."
        )

    def _resolve_chat_from_registry(
        self,
        defaults: SystemAiDefaults,
        purpose: Purpose,
        *,
        preferred_chat_model: str | None,
    ) -> ResolvedAiProfile:
        try:
            provider = validate_provider(defaults.chat_provider)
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

        card = self._providers.get_provider_card(provider)
        if card is None or card.status != "active":
            raise ProfileActivationError("Provider does not support this purpose.")

        allowed = _require_allowlist(
            _eligible_model_ids(self._providers, provider, purpose="chat")
        )
        default_chat = _require_nonblank(defaults.chat_model, field="default_chat_model")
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
            base_url = validate_base_url(provider, card.base_url)
        except ProfileValidationError as error:
            raise ProfileActivationError("profile is invalid") from error

        credential_id = _require_active_by_provider(self._credentials, provider)
        return ResolvedAiProfile(
            purpose=purpose,
            provider=provider,
            model_id=model_id,
            base_url=base_url,
            credential_id=credential_id,
            parameters={},
            source="sql",
        )

    def _resolve_embedding_from_registry(
        self, defaults: SystemAiDefaults
    ) -> ResolvedAiProfile:
        try:
            provider = validate_provider(defaults.embedding_provider)
        except (UnknownProviderError, ProfileValidationError) as error:
            raise ProfileActivationError(
                "Provider does not support this purpose."
            ) from error
        try:
            require_provider_purpose(provider, "embedding")
        except (UnknownProviderError, UnsupportedProviderPurposeError) as error:
            raise ProfileActivationError(
                "Provider does not support this purpose."
            ) from error

        card = self._providers.get_provider_card(provider)
        if card is None or card.status != "active":
            raise ProfileActivationError("Provider does not support this purpose.")

        allowed = set(
            _eligible_model_ids(self._providers, provider, purpose="embedding")
        )
        model_id = _require_nonblank(
            defaults.embedding_model, field="embedding_model"
        )
        try:
            model_id = validate_model_id(model_id)
            base_url = validate_base_url(provider, card.base_url)
        except ProfileValidationError as error:
            raise ProfileActivationError("profile is invalid") from error
        if model_id not in allowed:
            raise ProfileValidationError(
                "embedding_model is not in the provider allowlist"
            )

        credential_id = _require_active_by_provider(self._credentials, provider)
        return ResolvedAiProfile(
            purpose="embedding",
            provider=provider,
            model_id=model_id,
            base_url=base_url,
            credential_id=credential_id,
            parameters={},
            source="sql",
        )

    def _resolve_judge_from_registry(
        self, defaults: SystemAiDefaults
    ) -> ResolvedAiProfile:
        """Resolve the shared Settings-only Judge default (#576).

        Never falls back to ``RAG_JUDGE_*``. Missing or ineligible Settings fail
        closed with an admin-facing configuration error.
        """
        try:
            provider = validate_provider(defaults.judge_provider)
        except (UnknownProviderError, ProfileValidationError) as error:
            raise ProfileActivationError(
                "The configured Judge provider is invalid. Clear or replace it "
                "in System AI Settings."
            ) from error
        try:
            require_provider_purpose(provider, "chat")
        except (UnknownProviderError, UnsupportedProviderPurposeError) as error:
            raise ProfileActivationError(
                "The configured Judge provider does not support chat. Clear or "
                "replace it in System AI Settings."
            ) from error

        card = self._providers.get_provider_card(provider)
        if card is None or card.status != "active":
            raise ProfileActivationError(
                "The configured Judge provider is not active. Clear or replace "
                "it in System AI Settings."
            )

        allowed = set(
            _eligible_model_ids(self._providers, provider, purpose="judge")
        )
        model_id = _require_nonblank(defaults.judge_model, field="judge_model")
        try:
            model_id = validate_model_id(model_id)
            base_url = validate_base_url(provider, card.base_url)
        except ProfileValidationError as error:
            raise ProfileActivationError(
                "The configured Judge model is invalid. Clear or replace it in "
                "System AI Settings."
            ) from error
        if model_id not in allowed:
            raise ProfileActivationError(
                "The configured Judge model is no longer eligible. Clear or "
                "replace it in System AI Settings."
            )

        credential_id = _require_active_by_provider(self._credentials, provider)
        return ResolvedAiProfile(
            purpose="judge",
            provider=provider,
            model_id=model_id,
            base_url=base_url,
            credential_id=credential_id,
            parameters={},
            source="sql",
        )


def _eligible_model_ids(
    providers: SystemAiProvidersRepository,
    provider: str,
    *,
    purpose: str,
) -> tuple[str, ...]:
    """Return model ids that pass the shared #533 defaults eligibility predicate."""
    return tuple(
        m.model_id
        for m in providers.list_eligible_default_models(provider, purpose=purpose)
    )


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


def _require_active_by_provider(
    store: DeploymentCredentialStore, provider: str
) -> str | None:
    if is_credentialless_provider(provider):
        return None
    active = store.get_active(provider)
    if active is None or active.status is not CredentialStatus.ACTIVE:
        raise ProfileCredentialError(
            f"active {provider} credential is required"
        )
    return active.credential_id
