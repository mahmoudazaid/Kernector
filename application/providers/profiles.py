"""Activate and resolve workspace AI purpose profiles (#463)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from domain.errors import UnsupportedProviderPurposeError, UnknownProviderError
from domain.providers.capabilities import Purpose
from domain.providers.credentials import CredentialStatus
from domain.providers.errors import (
    ProfileActivationError,
    ProfileCredentialError,
    ProfileNotFoundError,
    ProfileValidationError,
)
from domain.providers.gating import require_provider_purpose
from domain.providers.ports import CredentialStore, ProfileStore
from domain.providers.profiles import (
    ProfileStatus,
    ResolvedAiProfile,
    WorkspaceAiProfile,
    is_credentialless_provider,
    new_profile_id,
    validate_base_url,
    validate_credential_id,
    validate_model_id,
    validate_parameters,
    validate_profile_id,
    validate_provider,
    validate_purpose,
)

__all__ = [
    "ActivateWorkspaceAiProfile",
    "ActivateWorkspaceAiProfileRequest",
    "EnvAiFallbackView",
    "ResolveWorkspaceAiProfile",
    "map_env_fallback_profile",
]


@dataclass(frozen=True, slots=True)
class ActivateWorkspaceAiProfileRequest:
    purpose: str
    provider: str
    model_id: str
    base_url: str | None
    credential_id: str | None
    parameters: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class EnvAiFallbackView:
    """Non-secret env bootstrap fields for purpose resolution (no API keys)."""

    llm_provider: str
    openrouter_model: str | None = None
    openrouter_base_url: str | None = None
    openrouter_embedding_model: str | None = None
    openrouter_rewrite_model: str | None = None
    ollama_model: str | None = None
    ollama_base_url: str | None = None
    openai_model: str | None = None
    openai_embedding_model: str | None = None
    anthropic_model: str | None = None
    gemini_model: str | None = None
    gemini_embedding_model: str | None = None
    rag_judge_provider: str | None = None
    rag_judge_model: str | None = None
    rag_judge_base_url: str | None = None


class ActivateWorkspaceAiProfile:
    """Validate and persist an active purpose profile for the workspace."""

    def __init__(
        self,
        *,
        profile_store: ProfileStore,
        credential_store: CredentialStore,
        new_id: Callable[[], str] = new_profile_id,
    ) -> None:
        self._profiles = profile_store
        self._credentials = credential_store
        self._new_id = new_id

    def execute(
        self, request: ActivateWorkspaceAiProfileRequest
    ) -> WorkspaceAiProfile:
        purpose = validate_purpose(request.purpose)
        provider = validate_provider(request.provider)
        model_id = validate_model_id(request.model_id)
        try:
            require_provider_purpose(provider, purpose)
        except (UnknownProviderError, UnsupportedProviderPurposeError) as error:
            raise ProfileActivationError(
                "Provider does not support this purpose."
            ) from error
        try:
            base_url = validate_base_url(provider, request.base_url)
            parameters = validate_parameters(provider, request.parameters)
        except ProfileValidationError:
            raise
        except ProfileActivationError:
            raise
        credential_id = _require_credential_for_activation(
            self._credentials, provider=provider, credential_id=request.credential_id
        )
        return self._profiles.upsert(
            profile_id=validate_profile_id(self._new_id()),
            purpose=purpose,
            provider=provider,
            model_id=model_id,
            base_url=base_url,
            credential_id=credential_id,
            parameters=parameters,
            status=ProfileStatus.ACTIVE,
        )


class ResolveWorkspaceAiProfile:
    """Resolve effective non-secret configuration for a purpose."""

    def __init__(
        self,
        *,
        profile_store: ProfileStore,
        credential_store: CredentialStore,
        workspace_id: str,
        env_fallback_enabled: bool,
        env_fallback_workspace_id: str | None,
        env_fallback: EnvAiFallbackView | None = None,
    ) -> None:
        self._profiles = profile_store
        self._credentials = credential_store
        self._workspace_id = workspace_id
        self._env_fallback_enabled = env_fallback_enabled
        self._env_fallback_workspace_id = env_fallback_workspace_id
        self._env_fallback = env_fallback

    def execute(self, purpose: str) -> ResolvedAiProfile:
        known_purpose = validate_purpose(purpose)
        profile = self._profiles.get(known_purpose)
        if profile is not None:
            return _resolve_sql_profile(profile, self._credentials)
        if not self._env_fallback_allowed():
            raise ProfileNotFoundError("profile not found")
        if self._env_fallback is None:
            raise ProfileNotFoundError("profile not found")
        return map_env_fallback_profile(self._env_fallback, known_purpose)

    def _env_fallback_allowed(self) -> bool:
        if not self._env_fallback_enabled:
            return False
        if self._env_fallback_workspace_id is None:
            return False
        return self._workspace_id == self._env_fallback_workspace_id


def map_env_fallback_profile(
    view: EnvAiFallbackView, purpose: Purpose
) -> ResolvedAiProfile:
    """Map env bootstrap view to a sanitized resolved profile (no secrets)."""
    if purpose == "chat":
        provider, model_id, base_url = _chat_from_env(view)
    elif purpose == "embedding":
        provider, model_id, base_url = _embedding_from_env(view)
    elif purpose == "rewrite":
        provider, model_id, base_url = _rewrite_from_env(view)
    elif purpose == "judge":
        provider, model_id, base_url = _judge_from_env(view)
    else:
        raise ProfileNotFoundError("profile not found")
    try:
        require_provider_purpose(provider, purpose)
        if base_url is not None or is_credentialless_provider(provider):
            base_url = validate_base_url(provider, base_url)
        model_id = validate_model_id(model_id)
    except (UnknownProviderError, UnsupportedProviderPurposeError) as error:
        raise ProfileActivationError(
            "Provider does not support this purpose."
        ) from error
    except ProfileValidationError as error:
        raise ProfileNotFoundError("env fallback configuration incomplete") from error
    return ResolvedAiProfile(
        purpose=purpose,
        provider=provider,
        model_id=model_id,
        base_url=base_url,
        credential_id=None,
        parameters={},
        source="env",
    )


def _resolve_sql_profile(
    profile: WorkspaceAiProfile, credentials: CredentialStore
) -> ResolvedAiProfile:
    if profile.status is not ProfileStatus.ACTIVE:
        raise ProfileActivationError("profile is not active")
    try:
        provider = validate_provider(profile.provider)
        purpose = validate_purpose(profile.purpose)
        require_provider_purpose(provider, purpose)
        model_id = validate_model_id(profile.model_id)
        base_url = validate_base_url(provider, profile.base_url)
        parameters = validate_parameters(provider, profile.parameters)
    except (UnknownProviderError, UnsupportedProviderPurposeError) as error:
        raise ProfileActivationError(
            "Provider does not support this purpose."
        ) from error
    except ProfileValidationError as error:
        raise ProfileActivationError("profile is invalid") from error
    credential_id = _require_credential_for_resolution(
        credentials, provider=provider, credential_id=profile.credential_id
    )
    return ResolvedAiProfile(
        purpose=purpose,
        provider=provider,
        model_id=model_id,
        base_url=base_url,
        credential_id=credential_id,
        parameters=parameters,
        source="sql",
    )


def _require_credential_for_activation(
    store: CredentialStore, *, provider: str, credential_id: str | None
) -> str | None:
    if is_credentialless_provider(provider):
        if credential_id is not None and str(credential_id).strip():
            raise ProfileCredentialError("credential is not allowed for provider")
        return None
    if credential_id is None or not str(credential_id).strip():
        raise ProfileCredentialError("credential is required")
    return _require_active_matching_credential(
        store, provider=provider, credential_id=credential_id
    )


def _require_credential_for_resolution(
    store: CredentialStore, *, provider: str, credential_id: str | None
) -> str | None:
    if is_credentialless_provider(provider):
        if credential_id is not None and str(credential_id).strip():
            raise ProfileCredentialError("credential is not allowed for provider")
        return None
    if credential_id is None or not str(credential_id).strip():
        raise ProfileCredentialError("credential is required")
    return _require_active_matching_credential(
        store, provider=provider, credential_id=credential_id
    )


def _require_active_matching_credential(
    store: CredentialStore, *, provider: str, credential_id: str
) -> str:
    known_id = validate_credential_id(credential_id)
    meta = store.get(known_id)
    if meta is None:
        raise ProfileCredentialError("credential not found")
    if meta.status is not CredentialStatus.ACTIVE:
        raise ProfileCredentialError("credential is not active")
    if meta.provider != provider:
        raise ProfileCredentialError("credential provider mismatch")
    return known_id


def _chat_from_env(view: EnvAiFallbackView) -> tuple[str, str, str | None]:
    provider = validate_provider(view.llm_provider)
    model_id, base_url = _provider_chat_model(view, provider)
    if not model_id:
        raise ProfileNotFoundError("env fallback configuration incomplete")
    return provider, model_id, base_url


def _embedding_from_env(view: EnvAiFallbackView) -> tuple[str, str, str | None]:
    # Preserve build_embedding_model default: openrouter, not LLM_PROVIDER.
    provider = "openrouter"
    model_id = (view.openrouter_embedding_model or "").strip() or None
    if not model_id:
        raise ProfileNotFoundError("env fallback configuration incomplete")
    return provider, model_id, view.openrouter_base_url


def _rewrite_from_env(view: EnvAiFallbackView) -> tuple[str, str, str | None]:
    chat_provider = validate_provider(view.llm_provider)
    if chat_provider in {"openrouter", "ollama"}:
        model_id = (
            (view.openrouter_rewrite_model or view.openrouter_model or "").strip()
            or None
        )
        if not model_id:
            raise ProfileNotFoundError("env fallback configuration incomplete")
        return "openrouter", model_id, view.openrouter_base_url
    model_id, base_url = _provider_chat_model(view, chat_provider)
    if not model_id:
        raise ProfileNotFoundError("env fallback configuration incomplete")
    return chat_provider, model_id, base_url


def _judge_from_env(view: EnvAiFallbackView) -> tuple[str, str, str | None]:
    if not view.rag_judge_provider or not view.rag_judge_model:
        raise ProfileNotFoundError("env fallback configuration incomplete")
    provider = validate_provider(view.rag_judge_provider)
    model_id = validate_model_id(view.rag_judge_model)
    base_url = view.rag_judge_base_url
    if provider == "ollama" and not (base_url or view.ollama_base_url):
        raise ProfileNotFoundError("env fallback configuration incomplete")
    if provider == "ollama":
        base_url = base_url or view.ollama_base_url
    elif provider == "openrouter":
        base_url = base_url or view.openrouter_base_url
    return provider, model_id, base_url


def _provider_chat_model(
    view: EnvAiFallbackView, provider: str
) -> tuple[str | None, str | None]:
    if provider == "openrouter":
        return view.openrouter_model, view.openrouter_base_url
    if provider == "ollama":
        return view.ollama_model, view.ollama_base_url
    if provider == "openai":
        return view.openai_model, None
    if provider == "anthropic":
        return view.anthropic_model, None
    if provider == "gemini":
        return view.gemini_model, None
    return None, None
