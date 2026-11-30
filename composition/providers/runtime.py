"""Request/operation-scoped workspace AI runtime (#464)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from application.providers.materialize import (
    MaterializeChatModel,
    MaterializeEmbeddingModel,
)
from application.providers.profiles import (
    EnvAiFallbackView,
    ResolveWorkspaceAiProfile,
)
from domain.ports import ChatModel, EmbeddingModel
from domain.providers.errors import ProfileCredentialError
from domain.providers.ports import CredentialSecretReveal, CredentialStore, ProfileStore
from domain.providers.profiles import ResolvedAiProfile, is_credentialless_provider
from infrastructure.config import Settings

from composition.providers.adapters import (
    build_chat_adapter,
    build_embedding_adapter,
)

__all__ = [
    "EnvAiSecretSource",
    "WorkspaceAiRuntime",
    "build_env_ai_fallback_view",
    "build_workspace_ai_runtime",
]


class EnvSecretSource(Protocol):
    def secret_for(self, provider: str, *, workspace_id: str) -> str: ...


@dataclass(frozen=True, slots=True)
class EnvAiSecretSource:
    """Composition-only env API-key source for ``source=\"env\"`` profiles."""

    workspace_id: str
    allowed_workspace_id: str
    openrouter_api_key: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None

    def secret_for(self, provider: str, *, workspace_id: str) -> str:
        if workspace_id != self.allowed_workspace_id:
            raise ProfileCredentialError("env secret fallback workspace mismatch")
        key = {
            "openrouter": self.openrouter_api_key,
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.gemini_api_key,
        }.get(provider)
        if key is None or not str(key).strip():
            raise ProfileCredentialError("env secret not configured")
        return str(key)


@dataclass
class WorkspaceAiRuntime:
    """One trusted workspace operation: resolve + materialize with purpose memo."""

    workspace_id: str
    resolve: ResolveWorkspaceAiProfile
    reveal: CredentialSecretReveal
    materialize_chat: MaterializeChatModel
    env_secrets: EnvSecretSource | None = None
    materialize_embedding: MaterializeEmbeddingModel | None = None
    _chat: ChatModel | None = field(default=None, init=False, repr=False)
    _embedding: EmbeddingModel | None = field(default=None, init=False, repr=False)
    _profiles: dict[str, ResolvedAiProfile] = field(
        default_factory=dict, init=False, repr=False
    )
    _purpose_chat: dict[str, ChatModel] = field(
        default_factory=dict, init=False, repr=False
    )

    def resolved(self, purpose: str) -> ResolvedAiProfile:
        if purpose not in self._profiles:
            self._profiles[purpose] = self.resolve.execute(purpose)
        return self._profiles[purpose]

    def chat_model(self) -> ChatModel:
        if self._chat is None:
            profile = self.resolved("chat")
            self._chat = self.materialize_chat.execute(
                profile, secret=self._secret_for(profile)
            )
        return self._chat

    def embedding_model(self) -> EmbeddingModel:
        if self.materialize_embedding is None:
            raise ProfileCredentialError("embedding materializer is not configured")
        if self._embedding is None:
            profile = self.resolved("embedding")
            self._embedding = self.materialize_embedding.execute(
                profile, secret=self._secret_for(profile)
            )
        return self._embedding

    def purpose_chat_model(self, purpose: str) -> ChatModel:
        """Materialize a chat-capable purpose (``chat`` or ``judge``) once per op."""
        if purpose == "chat":
            return self.chat_model()
        if purpose != "judge":
            raise ProfileCredentialError("unsupported chat purpose")
        if purpose not in self._purpose_chat:
            profile = self.resolved(purpose)
            # Adapters are chat-shaped; materializer requires purpose == "chat".
            self._purpose_chat[purpose] = self.materialize_chat.execute(
                ResolvedAiProfile(
                    purpose="chat",
                    provider=profile.provider,
                    model_id=profile.model_id,
                    base_url=profile.base_url,
                    credential_id=profile.credential_id,
                    parameters=profile.parameters,
                    source=profile.source,
                ),
                secret=self._secret_for(profile),
            )
        return self._purpose_chat[purpose]

    def _secret_for(self, profile: ResolvedAiProfile) -> str | None:
        if is_credentialless_provider(profile.provider):
            return None
        if profile.credential_id is not None:
            return self.reveal.reveal_credential(
                profile.credential_id, expected_provider=profile.provider
            )
        if profile.source != "env":
            raise ProfileCredentialError("credential secret is required")
        if self.env_secrets is None:
            raise ProfileCredentialError("env secret not configured")
        return self.env_secrets.secret_for(
            profile.provider, workspace_id=self.workspace_id
        )


def build_env_ai_fallback_view(settings: Settings) -> EnvAiFallbackView:
    """Map Settings non-secret fields into the #463 env fallback view."""
    judge = settings.rag_judge
    return EnvAiFallbackView(
        llm_provider=settings.provider,
        openrouter_model=settings.openrouter.model,
        openrouter_base_url=settings.openrouter.base_url,
        openrouter_embedding_model=settings.openrouter.embedding_model,
        openrouter_rewrite_model=settings.openrouter.rewrite_model,
        ollama_model=settings.ollama.model,
        ollama_base_url=settings.ollama.base_url,
        openai_model=settings.openai.model,
        openai_embedding_model=settings.openai.embedding_model,
        anthropic_model=settings.anthropic.model,
        gemini_model=settings.gemini.model,
        gemini_embedding_model=settings.gemini.embedding_model,
        rag_judge_provider=judge.provider if judge else None,
        rag_judge_model=judge.model if judge else None,
        rag_judge_base_url=judge.base_url if judge else None,
    )


def build_workspace_ai_runtime(
    settings: Settings,
    *,
    workspace_id: str,
    profile_store: ProfileStore | None = None,
    credential_store: CredentialStore | None = None,
    reveal: CredentialSecretReveal | None = None,
) -> WorkspaceAiRuntime:
    """Wire a request/operation-scoped runtime for *workspace_id*."""
    from composition.providers.stores import (
        build_credential_reveal,
        build_credential_store,
        build_profile_store,
    )

    if profile_store is None:
        profile_store = build_profile_store(settings, workspace_id)
    if credential_store is None:
        credential_store = build_credential_store(settings, workspace_id)
    if reveal is None:
        reveal = build_credential_reveal(settings, workspace_id)
    env_secrets = None
    if (
        settings.workspace_ai_env_fallback
        and settings.workspace_ai_env_fallback_workspace_id == workspace_id
    ):
        env_secrets = EnvAiSecretSource(
            workspace_id=workspace_id,
            allowed_workspace_id=settings.workspace_ai_env_fallback_workspace_id,
            openrouter_api_key=settings.openrouter.api_key,
            openai_api_key=settings.openai.api_key,
            anthropic_api_key=settings.anthropic.api_key,
            gemini_api_key=settings.gemini.api_key,
        )
    resolve = ResolveWorkspaceAiProfile(
        profile_store=profile_store,
        credential_store=credential_store,
        workspace_id=workspace_id,
        env_fallback_enabled=settings.workspace_ai_env_fallback,
        env_fallback_workspace_id=settings.workspace_ai_env_fallback_workspace_id,
        env_fallback=(
            build_env_ai_fallback_view(settings)
            if settings.workspace_ai_env_fallback
            else None
        ),
    )
    return WorkspaceAiRuntime(
        workspace_id=workspace_id,
        resolve=resolve,
        reveal=reveal,
        env_secrets=env_secrets,
        materialize_chat=MaterializeChatModel(build_chat_adapter),
        materialize_embedding=MaterializeEmbeddingModel(build_embedding_adapter),
    )
