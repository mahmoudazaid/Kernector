"""Application use cases for System AI providers — fake port (#527)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from application.providers.system_ai_providers import (
    AddProviderModel,
    AddProviderModelRequest,
    DisableSystemAiProvider,
    ListSystemAiProviders,
    RevokeSystemAiProvider,
    SaveSystemAiDefaults,
    SaveSystemAiDefaultsRequest,
    UpsertOllamaProvider,
    UpsertOllamaProviderRequest,
    UpsertOpenRouterProvider,
    UpsertOpenRouterProviderRequest,
)
from domain.providers.errors import ProfileValidationError
from domain.providers.system_ai_providers import (
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
)


class FakeSystemAiProvidersRepository:
    def __init__(self) -> None:
        self.cards: dict[str, ProviderCardView] = {}
        self.models: dict[tuple[str, str], ProviderModelView] = {}
        self.defaults = SystemAiDefaults(
            chat_provider=None,
            chat_model=None,
            embedding_provider=None,
            embedding_model=None,
        )
        self.disabled: set[str] = set()
        self.revoked: set[str] = set()

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        return tuple(self.cards[p] for p in sorted(self.cards))

    def get_provider_card(self, provider: str) -> ProviderCardView | None:
        return self.cards.get(provider)

    def upsert_openrouter(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        api_key: str | None,
        actor_user_id: str,
        display_name: str | None = None,
    ) -> ProviderCardView:
        card = ProviderCardView(
            provider="openrouter",
            display_name=(display_name or "").strip() or "OpenRouter",
            status="active",
            base_url=base_url or "https://openrouter.ai/api/v1",
            request_timeout=request_timeout,
            probe_timeout=None,
            credential_key_hint=(api_key or "")[-4:] or None,
            credential_status="active",
            available_model_count=0,
            allowed_model_count=0,
            supports_embeddings=True,
        )
        self.cards["openrouter"] = card
        self.disabled.discard("openrouter")
        self.revoked.discard("openrouter")
        return card

    def upsert_ollama(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        probe_timeout: float | None,
        display_name: str | None = None,
    ) -> ProviderCardView:
        card = ProviderCardView(
            provider="ollama",
            display_name=(display_name or "").strip() or "Ollama",
            status="active",
            base_url=base_url or "http://localhost:11434",
            request_timeout=request_timeout,
            probe_timeout=probe_timeout,
            credential_key_hint=None,
            credential_status=None,
            available_model_count=0,
            allowed_model_count=0,
            supports_embeddings=False,
        )
        self.cards["ollama"] = card
        self.disabled.discard("ollama")
        self.revoked.discard("ollama")
        return card

    def enable_provider(self, provider: str) -> ProviderCardView:
        card = self.cards[provider]
        self.disabled.discard(provider)
        updated = ProviderCardView(**{**card.__dict__, "status": "active"})
        self.cards[provider] = updated
        return updated

    def disable_provider(self, provider: str) -> ProviderCardView:
        if self.defaults.chat_provider == provider or (
            self.defaults.embedding_provider == provider
        ):
            raise ProfileValidationError(
                "provider is used by AI defaults; change defaults before disabling"
            )
        card = self.cards[provider]
        self.disabled.add(provider)
        updated = ProviderCardView(**{**card.__dict__, "status": "disabled"})
        self.cards[provider] = updated
        return updated

    def revoke_provider(self, provider: str) -> ProviderCardView:
        if self.defaults.chat_provider == provider or (
            self.defaults.embedding_provider == provider
        ):
            raise ProfileValidationError(
                "provider is used by AI defaults; change defaults before disabling"
            )
        card = self.cards[provider]
        self.revoked.add(provider)
        updated = ProviderCardView(**{**card.__dict__, "status": "revoked"})
        self.cards[provider] = updated
        return updated

    def rotate_provider_key(
        self, provider: str, *, api_key: str, actor_user_id: str
    ) -> ProviderCardView:
        card = self.cards[provider]
        updated = ProviderCardView(
            **{**card.__dict__, "credential_key_hint": api_key[-4:]}
        )
        self.cards[provider] = updated
        return updated

    def list_models(self, provider: str) -> tuple[ProviderModelView, ...]:
        return tuple(
            m for (p, _), m in sorted(self.models.items()) if p == provider
        )

    def add_model(
        self,
        provider: str,
        *,
        model_id: str,
        display_name: str | None,
    ) -> ProviderModelView:
        view = ProviderModelView(
            provider=provider,  # type: ignore[arg-type]
            model_id=model_id,
            display_name=display_name or model_id,
            via_label=f"via {provider}",
            supports_chat=True,
            supports_embedding=False,
            capability_status="unverified",
            enabled=True,
            updated_at="2020-01-01T00:00:00+00:00",
        )
        self.models[(provider, model_id)] = view
        return view

    def set_model_enabled(
        self, provider: str, model_id: str, *, enabled: bool
    ) -> ProviderModelView:
        view = self.models[(provider, model_id)]
        updated = ProviderModelView(**{**view.__dict__, "enabled": enabled})
        self.models[(provider, model_id)] = updated
        return updated

    def remove_model(self, provider: str, model_id: str) -> None:
        del self.models[(provider, model_id)]

    def get_defaults(self) -> SystemAiDefaults:
        return self.defaults

    def save_defaults(
        self,
        *,
        chat_provider: str | None,
        chat_model: str | None,
        embedding_provider: str | None,
        embedding_model: str | None,
    ) -> SystemAiDefaults:
        if chat_provider in self.disabled or chat_provider in self.revoked:
            raise ProfileValidationError("chat provider is disabled")
        self.defaults = SystemAiDefaults(
            chat_provider=chat_provider,  # type: ignore[arg-type]
            chat_model=chat_model,
            embedding_provider=embedding_provider,  # type: ignore[arg-type]
            embedding_model=embedding_model,
        )
        return self.defaults


def test_application_module_has_no_infrastructure_import() -> None:
    path = (
        Path(__file__).resolve().parents[3]
        / "application"
        / "providers"
        / "system_ai_providers.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("infrastructure")
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            assert not node.module.startswith("infrastructure")


def test_use_cases_delegate_through_port() -> None:
    repo = FakeSystemAiProvidersRepository()
    UpsertOpenRouterProvider(repository=repo).execute(
        UpsertOpenRouterProviderRequest(
            base_url=None,
            request_timeout=60,
            api_key="test-openrouter-secret",
            actor_user_id="usr_admin",
        )
    )
    UpsertOllamaProvider(repository=repo).execute(
        UpsertOllamaProviderRequest(
            base_url="http://localhost:11434",
            request_timeout=30,
            probe_timeout=5,
        )
    )
    AddProviderModel(repository=repo).execute(
        "openrouter",
        AddProviderModelRequest(model_id="openai/gpt-4o-mini"),
    )
    SaveSystemAiDefaults(repository=repo).execute(
        SaveSystemAiDefaultsRequest(
            chat_provider="openrouter",
            chat_model="openai/gpt-4o-mini",
            embedding_provider=None,
            embedding_model=None,
        )
    )
    cards = ListSystemAiProviders(repository=repo).execute()
    assert {c.provider for c in cards} == {"openrouter", "ollama"}
    with pytest.raises(ProfileValidationError, match="AI defaults"):
        DisableSystemAiProvider(repository=repo).execute("openrouter")
    with pytest.raises(ProfileValidationError, match="AI defaults"):
        RevokeSystemAiProvider(repository=repo).execute("openrouter")
