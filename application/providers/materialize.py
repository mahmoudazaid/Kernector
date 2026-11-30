"""Materialize purpose adapters from resolved workspace AI profiles (#464)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

from domain.ports import ChatModel, EmbeddingModel
from domain.providers.errors import ProfileActivationError, ProfileCredentialError
from domain.providers.profiles import (
    ResolvedAiProfile,
    is_credentialless_provider,
)

__all__ = [
    "ChatAdapterFactory",
    "EmbeddingAdapterFactory",
    "MaterializeChatModel",
    "MaterializeEmbeddingModel",
]


class ChatAdapterFactory(Protocol):
    def __call__(
        self,
        *,
        provider: str,
        model_id: str,
        base_url: str | None,
        secret: str | None,
        parameters: Mapping[str, object],
    ) -> ChatModel: ...


class EmbeddingAdapterFactory(Protocol):
    def __call__(
        self,
        *,
        provider: str,
        model_id: str,
        base_url: str | None,
        secret: str | None,
        parameters: Mapping[str, object],
    ) -> EmbeddingModel: ...


class MaterializeChatModel:
    """Build a chat adapter from a sanitized resolved profile + injected secret.

    Never reads ``os.environ`` or vault secrets; composition supplies *secret*
    (vault reveal for SQL profiles, composition-only env source for ``env``).
    """

    def __init__(self, factory: ChatAdapterFactory) -> None:
        self._factory = factory

    def execute(
        self, profile: ResolvedAiProfile, *, secret: str | None
    ) -> ChatModel:
        if profile.purpose != "chat":
            raise ProfileActivationError("purpose is not chat")
        _require_secret_policy(profile, secret)
        return self._factory(
            provider=profile.provider,
            model_id=profile.model_id,
            base_url=profile.base_url,
            secret=secret,
            parameters=profile.parameters,
        )


class MaterializeEmbeddingModel:
    """Build an embedding adapter from a sanitized resolved profile + secret."""

    def __init__(self, factory: EmbeddingAdapterFactory) -> None:
        self._factory = factory

    def execute(
        self, profile: ResolvedAiProfile, *, secret: str | None
    ) -> EmbeddingModel:
        if profile.purpose != "embedding":
            raise ProfileActivationError("purpose is not embedding")
        _require_secret_policy(profile, secret)
        return self._factory(
            provider=profile.provider,
            model_id=profile.model_id,
            base_url=profile.base_url,
            secret=secret,
            parameters=profile.parameters,
        )


def _require_secret_policy(
    profile: ResolvedAiProfile, secret: str | None
) -> None:
    if is_credentialless_provider(profile.provider):
        if secret is not None and str(secret).strip():
            raise ProfileCredentialError("credential is not allowed for provider")
        return
    if profile.credential_id is not None:
        if secret is None or not str(secret).strip():
            raise ProfileCredentialError("credential secret is required")
        return
    # Env-sourced profiles: composition must still inject a non-empty secret
    # for credentialed providers before calling the materializer.
    if secret is None or not str(secret).strip():
        raise ProfileCredentialError("credential secret is required")
