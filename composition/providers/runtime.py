"""Request/operation-scoped AI runtime inheriting deployment System AI (#521)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from application.providers.materialize import (
    MaterializeChatModel,
    MaterializeEmbeddingModel,
)
from application.providers.profiles import EnvAiFallbackView
from application.providers.resolve_deployment_ai import ResolveDeploymentAiPurpose
from composition.providers.deployment_ai_readiness import (
    require_deployment_ai_promotion_ready,
)
from domain.ports import ChatModel, EmbeddingModel
from domain.providers.errors import (
    JudgePurposeUnavailableError,
    ProfileCredentialError,
)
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


class AiPurposeResolve(Protocol):
    def execute(self, purpose: str) -> ResolvedAiProfile: ...


class CredentialReveal(Protocol):
    def reveal_credential(
        self, credential_id: str, *, expected_provider: str
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class EnvAiSecretSource:
    """Composition-only env API-key source for ``source=\"env\"`` profiles.

    When *allowed_workspace_id* is ``None``, any workspace may use env secrets
    (deployment-wide bootstrap for #521).
    """

    workspace_id: str
    allowed_workspace_id: str | None
    openrouter_api_key: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None

    def secret_for(self, provider: str, *, workspace_id: str) -> str:
        if (
            self.allowed_workspace_id is not None
            and workspace_id != self.allowed_workspace_id
        ):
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


@dataclass(frozen=True, slots=True)
class _PreferredChatResolve:
    """Bind optional preferred chat model into the resolve Protocol."""

    inner: ResolveDeploymentAiPurpose
    preferred_chat_model: str | None

    def execute(self, purpose: str) -> ResolvedAiProfile:
        return self.inner.execute(
            purpose, preferred_chat_model=self.preferred_chat_model
        )


@dataclass
class WorkspaceAiRuntime:
    """One trusted workspace operation: resolve + materialize with purpose memo.

    AI configuration is deployment-scoped (#521); *workspace_id* is retained for
    data-tenancy callers and env secret attribution only.
    """

    workspace_id: str
    resolve: AiPurposeResolve
    reveal: CredentialReveal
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
        """Materialize a chat-capable purpose once per op.

        ``rewrite`` shares the chat adapter. ``judge`` fails closed in v1 (#521).
        """
        if purpose == "chat":
            return self.chat_model()
        if purpose == "rewrite":
            if purpose not in self._purpose_chat:
                profile = self.resolved("rewrite")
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
        if purpose == "judge":
            # Fail closed before materialization (#521).
            self.resolved("judge")
            raise JudgePurposeUnavailableError(
                "judge purpose is unavailable until purpose overrides are enabled"
            )
        raise ProfileCredentialError("unsupported chat purpose")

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
    """Map Settings non-secret fields into the env fallback view."""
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
    preferred_chat_model: str | None = None,
    providers=None,
    deployment_credential_store=None,
    reveal: CredentialReveal | None = None,
    ensure_promotion_ready: Callable[[], None] | None = None,
) -> WorkspaceAiRuntime:
    """Wire a request/operation-scoped runtime inheriting deployment System AI."""
    from composition.providers.stores import (
        build_deployment_credential_reveal,
        build_deployment_credential_store,
        require_catalog_sql_path,
    )
    from composition.providers.system_ai_providers_wiring import (
        build_system_ai_providers_repository_readonly,
    )
    from domain.providers.system_ai_providers import SystemAiDefaults

    if deployment_credential_store is None:
        deployment_credential_store = build_deployment_credential_store(settings)
    if reveal is None:
        reveal = build_deployment_credential_reveal(settings)

    from application.errors import ConfigurationError

    catalog_path: Path | None
    try:
        catalog_path = require_catalog_sql_path(settings)
    except ConfigurationError:
        catalog_path = None

    if providers is None:
        if catalog_path is not None:
            # Prefer read-only registry access so a configured deployment is
            # never replaced by empty defaults when the vault key is missing.
            providers = build_system_ai_providers_repository_readonly(settings)
        else:

            class _AbsentProviders:
                def get_defaults(self) -> SystemAiDefaults:
                    return SystemAiDefaults(
                        chat_provider=None,
                        chat_model=None,
                        embedding_provider=None,
                        embedding_model=None,
                    )

                def list_provider_cards(self):
                    return ()

                def get_provider_card(self, provider: str):
                    return None

                def list_models(self, provider: str):
                    return ()

                def list_eligible_default_models(self, provider_id: str, *, purpose: str):
                    return ()

            providers = _AbsentProviders()

    if ensure_promotion_ready is None and catalog_path is not None:
        path = catalog_path

        def _ensure_ready() -> None:
            require_deployment_ai_promotion_ready(path)

        ensure_promotion_ready = _ensure_ready

    env_enabled = bool(settings.workspace_ai_env_fallback)
    env_secrets = None
    if env_enabled:
        # Deployment-wide env bootstrap: any workspace may use env secrets.
        env_secrets = EnvAiSecretSource(
            workspace_id=workspace_id,
            allowed_workspace_id=None,
            openrouter_api_key=settings.openrouter.api_key,
            openai_api_key=settings.openai.api_key,
            anthropic_api_key=settings.anthropic.api_key,
            gemini_api_key=settings.gemini.api_key,
        )

    resolve = ResolveDeploymentAiPurpose(
        providers=providers,
        credential_store=deployment_credential_store,
        env_fallback_enabled=env_enabled,
        env_fallback=(build_env_ai_fallback_view(settings) if env_enabled else None),
        ensure_promotion_ready=ensure_promotion_ready,
    )
    bound: AiPurposeResolve = _PreferredChatResolve(
        inner=resolve, preferred_chat_model=preferred_chat_model
    )
    return WorkspaceAiRuntime(
        workspace_id=workspace_id,
        resolve=bound,
        reveal=reveal,
        env_secrets=env_secrets,
        materialize_chat=MaterializeChatModel(build_chat_adapter),
        materialize_embedding=MaterializeEmbeddingModel(build_embedding_adapter),
    )
