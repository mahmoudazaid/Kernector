"""Deployment AI runtime inherits registry defaults across workspaces (#521/#527)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from application.providers.materialize import (
    MaterializeChatModel,
    MaterializeEmbeddingModel,
)
from application.providers.resolve_deployment_ai import ResolveDeploymentAiPurpose
from infrastructure.config import Settings
from composition.providers.runtime import (
    WorkspaceAiRuntime,
    build_workspace_ai_runtime,
)
from domain.providers.credentials import CredentialStatus, DeploymentCredential
from domain.providers.errors import (
    ProfileCredentialError,
    ProfileNotFoundError,
)
from domain.providers.defaults_eligibility import is_eligible_for_default
from domain.providers.system_ai_providers import (
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
)


@dataclass
class FakeChatModel:
    label: str


@dataclass
class FakeEmbeddingModel:
    label: str


@dataclass
class RecordingChatFactory:
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(
        self,
        *,
        provider: str,
        model_id: str,
        base_url: str | None,
        secret: str | None,
        parameters: dict[str, object],
    ) -> FakeChatModel:
        self.calls.append(
            {"provider": provider, "model_id": model_id, "secret": secret}
        )
        return FakeChatModel(f"{provider}:{model_id}")


@dataclass
class RecordingEmbeddingFactory:
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(
        self,
        *,
        provider: str,
        model_id: str,
        base_url: str | None,
        secret: str | None,
        parameters: dict[str, object],
    ) -> FakeEmbeddingModel:
        self.calls.append(
            {"provider": provider, "model_id": model_id, "secret": secret}
        )
        return FakeEmbeddingModel(f"{provider}:{model_id}")


@dataclass
class FakeReveal:
    secrets: dict[str, str] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)
    fail_with: Exception | None = None

    def reveal_credential(
        self, credential_id: str, *, expected_provider: str
    ) -> str:
        self.calls.append((credential_id, expected_provider))
        if self.fail_with is not None:
            raise self.fail_with
        if credential_id not in self.secrets:
            raise ProfileCredentialError("credential not found")
        return self.secrets[credential_id]


@dataclass
class FakeProvidersRepository:
    cards: dict[str, ProviderCardView] = field(default_factory=dict)
    models: dict[tuple[str, str], ProviderModelView] = field(default_factory=dict)
    defaults: SystemAiDefaults = field(
        default_factory=lambda: SystemAiDefaults(
            chat_provider=None,
            chat_model=None,
            embedding_provider=None,
            embedding_model=None,
        )
    )

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        return tuple(self.cards.values())

    def get_provider_card(self, provider: str) -> ProviderCardView | None:
        return self.cards.get(provider)

    def list_models(self, provider: str) -> tuple[ProviderModelView, ...]:
        return tuple(m for (p, _), m in self.models.items() if p == provider)

    def list_eligible_default_models(
        self, provider_id: str, *, purpose: str
    ) -> tuple[ProviderModelView, ...]:
        card = self.cards.get(provider_id)
        if card is None:
            return ()
        connection_status = (
            card.status
            if card.status in {"active", "disabled", "revoked"}
            else "active"
        )
        return tuple(
            model
            for model in self.list_models(provider_id)
            if is_eligible_for_default(
                connection_status=connection_status,
                model_enabled=model.enabled,
                model_availability=model.availability,
                capability_status=model.capability_status,
                supports_chat=model.supports_chat,
                supports_embedding=model.supports_embedding,
                purpose=purpose,  # type: ignore[arg-type]
            )
        )

    def get_defaults(self) -> SystemAiDefaults:
        return self.defaults


@dataclass
class FakeDeploymentCredentialStore:
    rows: dict[str, DeploymentCredential] = field(default_factory=dict)

    def insert_active(self, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def replace_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def rotate_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def disable_active(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def revoke_active(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def get_active(self, provider: str) -> DeploymentCredential | None:
        for row in self.rows.values():
            if row.provider == provider and row.status == CredentialStatus.ACTIVE:
                return row
        return None

    def get(self, credential_id: str) -> DeploymentCredential | None:
        return self.rows.get(credential_id)

    def list(self) -> tuple[DeploymentCredential, ...]:
        return tuple(self.rows.values())


def _active(credential_id: str = "cred_or") -> DeploymentCredential:
    return DeploymentCredential(
        credential_id=credential_id,
        provider="openrouter",
        key_hint="cret",
        status=CredentialStatus.ACTIVE,
        encryption_key_version=1,
        created_by="usr_admin",
        created_at="t",
        updated_at="t",
    )


def _providers(
    *,
    chat_provider: str | None = "openrouter",
    chat_model: str | None = "model-a",
    embedding_provider: str | None = "openrouter",
    embedding_model: str | None = "embed-a",
    judge_provider: str | None = None,
    judge_model: str | None = None,
) -> FakeProvidersRepository:
    if chat_provider is None and embedding_provider is None and judge_provider is None:
        return FakeProvidersRepository(
            cards={},
            models={},
            defaults=SystemAiDefaults(
                chat_provider=None,
                chat_model=None,
                embedding_provider=None,
                embedding_model=None,
                judge_provider=None,
                judge_model=None,
            ),
        )
    card = ProviderCardView(
        provider="openrouter",
        display_name="OpenRouter",
        status="active",
        base_url="https://openrouter.ai/api/v1",
        request_timeout=30.0,
        probe_timeout=None,
        credential_key_hint="cret",
        credential_status="active",
        available_model_count=0,
        allowed_model_count=2,
        supports_embeddings=True,
    )
    models = {
        ("openrouter", "model-a"): ProviderModelView(
            provider="openrouter",
            model_id="model-a",
            display_name="model-a",
            via_label="via OpenRouter",
            supports_chat=True,
            supports_embedding=False,
            capability_status="verified",
            enabled=True,
            updated_at="t",
            availability="available",
        ),
        ("openrouter", "model-b"): ProviderModelView(
            provider="openrouter",
            model_id="model-b",
            display_name="model-b",
            via_label="via OpenRouter",
            supports_chat=True,
            supports_embedding=False,
            capability_status="verified",
            enabled=True,
            updated_at="t",
            availability="available",
        ),
        ("openrouter", "embed-a"): ProviderModelView(
            provider="openrouter",
            model_id="embed-a",
            display_name="embed-a",
            via_label="via OpenRouter",
            supports_chat=False,
            supports_embedding=True,
            capability_status="verified",
            enabled=True,
            updated_at="t",
            availability="available",
        ),
    }
    return FakeProvidersRepository(
        cards={"openrouter": card},
        models=models,
        defaults=SystemAiDefaults(
            chat_provider=chat_provider,  # type: ignore[arg-type]
            chat_model=chat_model,
            embedding_provider=embedding_provider,  # type: ignore[arg-type]
            embedding_model=embedding_model,
            judge_provider=judge_provider,  # type: ignore[arg-type]
            judge_model=judge_model,
        ),
    )


@dataclass(frozen=True, slots=True)
class _BindPreferred:
    inner: ResolveDeploymentAiPurpose
    preferred_chat_model: str | None

    def execute(self, purpose: str):
        return self.inner.execute(
            purpose, preferred_chat_model=self.preferred_chat_model
        )


def _runtime(
    *,
    workspace_id: str,
    preferred_chat_model: str | None = None,
    reveal: FakeReveal | None = None,
    providers: FakeProvidersRepository | None = None,
) -> tuple[WorkspaceAiRuntime, RecordingChatFactory, FakeReveal]:
    creds = FakeDeploymentCredentialStore(rows={"cred_or": _active()})
    resolve = ResolveDeploymentAiPurpose(
        providers=providers or _providers(),
        credential_store=creds,
        ensure_promotion_ready=lambda: None,
    )
    chat_factory = RecordingChatFactory()
    emb_factory = RecordingEmbeddingFactory()
    reveal = reveal or FakeReveal(secrets={"cred_or": "deployment-secret"})
    runtime = WorkspaceAiRuntime(
        workspace_id=workspace_id,
        resolve=_BindPreferred(
            inner=resolve, preferred_chat_model=preferred_chat_model
        ),
        reveal=reveal,
        materialize_chat=MaterializeChatModel(chat_factory),
        materialize_embedding=MaterializeEmbeddingModel(emb_factory),
    )
    return runtime, chat_factory, reveal


def test_two_workspaces_resolve_identical_deployment_profiles() -> None:
    a, _, _ = _runtime(workspace_id="ws-a")
    b, _, _ = _runtime(workspace_id="ws-b")
    for purpose in ("chat", "rewrite", "embedding"):
        left = a.resolved(purpose)
        right = b.resolved(purpose)
        assert left.provider == right.provider
        assert left.model_id == right.model_id
        assert left.base_url == right.base_url
        assert left.credential_id == right.credential_id
        assert left.source == right.source == "sql"


def test_request_memoizes_purpose_resolution() -> None:
    runtime, _, _ = _runtime(workspace_id="ws-a")
    first = runtime.resolved("chat")
    second = runtime.resolved("chat")
    assert first is second
    rewrite = runtime.resolved("rewrite")
    assert rewrite.model_id == first.model_id
    assert rewrite.credential_id == first.credential_id


def test_chat_materialize_uses_deployment_reveal_once() -> None:
    runtime, factory, reveal = _runtime(workspace_id="ws-a")
    first = runtime.chat_model()
    second = runtime.chat_model()
    assert first is second
    assert factory.calls == [
        {"provider": "openrouter", "model_id": "model-a", "secret": "deployment-secret"}
    ]
    assert reveal.calls == [("cred_or", "openrouter")]


def test_judge_unset_fails_closed_with_settings_error() -> None:
    runtime, factory, _ = _runtime(workspace_id="ws-a")
    with pytest.raises(ProfileNotFoundError, match="Configure the default Judge"):
        runtime.resolved("judge")
    with pytest.raises(ProfileNotFoundError, match="Configure the default Judge"):
        runtime.purpose_chat_model("judge")
    assert factory.calls == []
    assert runtime.resolved("chat").model_id == "model-a"
    assert runtime.resolved("embedding").model_id == "embed-a"


def test_judge_purpose_chat_model_materializes_like_rewrite() -> None:
    runtime, factory, reveal = _runtime(
        workspace_id="ws-a",
        providers=_providers(
            judge_provider="openrouter",
            judge_model="model-b",
        ),
    )
    first = runtime.purpose_chat_model("judge")
    second = runtime.purpose_chat_model("judge")
    assert first is second
    assert first.label == "openrouter:model-b"
    assert factory.calls == [
        {"provider": "openrouter", "model_id": "model-b", "secret": "deployment-secret"}
    ]
    assert reveal.calls == [("cred_or", "openrouter")]
    rewrite = runtime.purpose_chat_model("rewrite")
    assert rewrite.label == "openrouter:model-a"


def test_reveal_failure_is_sanitized() -> None:
    reveal = FakeReveal(
        fail_with=ProfileCredentialError("credential not found")
    )
    runtime, factory, _ = _runtime(workspace_id="ws-a", reveal=reveal)
    with pytest.raises(ProfileCredentialError, match="credential not found") as caught:
        runtime.chat_model()
    assert "deployment-secret" not in str(caught.value)
    assert "sk-" not in str(caught.value)
    assert factory.calls == []


def test_preferred_model_allowlist_applied_at_runtime() -> None:
    runtime, factory, _ = _runtime(
        workspace_id="ws-a", preferred_chat_model="model-b"
    )
    runtime.chat_model()
    assert factory.calls[0]["model_id"] == "model-b"


def test_build_workspace_ai_runtime_uses_injected_deployment_stores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from infrastructure.config import Settings

    class _OpenRouter:
        api_key = None
        base_url = None
        model = "env-chat"
        embedding_model = "env-embed"
        rewrite_model = None
        timeout = 1.0

    class _Ollama:
        base_url = None
        model = None
        timeout = 1.0

    class _Provider:
        api_key = None
        model = None
        embedding_model = ""
        timeout = 1.0

    class _Catalog:
        sql_path = None
        workspace_id = None

    class _Vault:
        master_key = None
        key_version = None

    settings = Settings.__new__(Settings)
    object.__setattr__(settings, "workspace_ai_env_fallback", False)
    object.__setattr__(settings, "workspace_ai_env_fallback_workspace_id", None)
    object.__setattr__(settings, "provider", "openrouter")
    object.__setattr__(settings, "openrouter", _OpenRouter())
    object.__setattr__(settings, "ollama", _Ollama())
    object.__setattr__(settings, "openai", _Provider())
    object.__setattr__(settings, "anthropic", _Provider())
    object.__setattr__(settings, "gemini", _Provider())
    object.__setattr__(settings, "rag_judge", None)
    object.__setattr__(settings, "document_catalog", _Catalog())
    object.__setattr__(settings, "credential_vault", _Vault())

    creds = FakeDeploymentCredentialStore(rows={"cred_or": _active()})
    reveal = FakeReveal(secrets={"cred_or": "deployment-secret"})
    providers = _providers()
    a = build_workspace_ai_runtime(
        settings,
        workspace_id="ws-a",
        providers=providers,
        deployment_credential_store=creds,
        reveal=reveal,
        ensure_promotion_ready=lambda: None,
    )
    b = build_workspace_ai_runtime(
        settings,
        workspace_id="ws-b",
        providers=providers,
        deployment_credential_store=creds,
        reveal=reveal,
        ensure_promotion_ready=lambda: None,
    )
    assert a.resolved("chat").model_id == b.resolved("chat").model_id == "model-a"
    assert a.resolved("rewrite").model_id == b.resolved("rewrite").model_id
    assert a.resolved("embedding").model_id == b.resolved("embedding").model_id


def _legacy_env_settings(*, fallback_enabled: bool = True) -> Settings:
    class _OpenRouter:
        api_key = "sk-env-openrouter"
        base_url = "https://openrouter.ai/api/v1"
        model = "env-chat"
        embedding_model = "env-embed"
        rewrite_model = None
        timeout = 1.0

    class _Ollama:
        base_url = None
        model = None
        timeout = 1.0

    class _Provider:
        api_key = None
        model = None
        embedding_model = ""
        timeout = 1.0

    class _Catalog:
        sql_path = None
        workspace_id = None

    class _Vault:
        master_key = None
        key_version = None

    settings = Settings.__new__(Settings)
    object.__setattr__(settings, "workspace_ai_env_fallback", fallback_enabled)
    object.__setattr__(
        settings, "workspace_ai_env_fallback_workspace_id", "ws-a"
    )
    object.__setattr__(settings, "provider", "openrouter")
    object.__setattr__(settings, "openrouter", _OpenRouter())
    object.__setattr__(settings, "ollama", _Ollama())
    object.__setattr__(settings, "openai", _Provider())
    object.__setattr__(settings, "anthropic", _Provider())
    object.__setattr__(settings, "gemini", _Provider())
    object.__setattr__(settings, "rag_judge", None)
    object.__setattr__(settings, "document_catalog", _Catalog())
    object.__setattr__(settings, "credential_vault", _Vault())
    return settings


def test_enabled_env_bootstrap_fails_closed_when_defaults_absent() -> None:
    """#531: enabled-style legacy env + empty SQL registry → ProfileNotFoundError."""
    settings = _legacy_env_settings(fallback_enabled=True)
    empty = _providers(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
    )
    runtime = build_workspace_ai_runtime(
        settings,
        workspace_id="ws-a",
        providers=empty,
        deployment_credential_store=FakeDeploymentCredentialStore(),
        reveal=FakeReveal(),
        ensure_promotion_ready=lambda: None,
    )
    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        runtime.chat_model()
    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        runtime.embedding_model()
    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        runtime.resolved("chat")
