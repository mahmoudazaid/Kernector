"""Preference eligibility against System AI registry (#36)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from application.auth.preference_eligibility import (
    PreferenceEligibilityUnavailableError,
    evaluate_preference_pair,
    project_preference_pair,
)
from application.auth.preferences import catalog_allows_pair
from application.errors import ApplicationValidationError
from application.runtime_settings import (
    OllamaSettingsView,
    OpenRouterSettingsView,
    RuntimeConstraints,
    RuntimeSettingsCatalog,
)
from domain.providers.system_ai_providers import ProviderCardView, ProviderModelView


def _card(
    provider: str,
    *,
    status: str = "active",
) -> ProviderCardView:
    return ProviderCardView(
        provider=provider,  # type: ignore[arg-type]
        display_name=provider,
        status=status,  # type: ignore[arg-type]
        base_url="http://example",
        request_timeout=30.0,
        probe_timeout=None,
        credential_key_hint=None,
        credential_status=None,
        available_model_count=0,
        allowed_model_count=0,
        supports_embeddings=True,
    )


def _model(
    provider: str,
    model_id: str,
    *,
    supports_chat: bool = True,
    supports_embedding: bool = False,
    capability_status: str = "verified",
    enabled: bool = True,
    availability: str = "available",
) -> ProviderModelView:
    return ProviderModelView(
        provider=provider,  # type: ignore[arg-type]
        model_id=model_id,
        display_name=model_id,
        via_label=provider,
        supports_chat=supports_chat,
        supports_embedding=supports_embedding,
        capability_status=capability_status,  # type: ignore[arg-type]
        enabled=enabled,
        updated_at="2026-01-01T00:00:00+00:00",
        availability=availability,  # type: ignore[arg-type]
    )


@dataclass
class _FakeRepo:
    cards: tuple[ProviderCardView, ...] = ()
    eligible_by_provider: dict[str, tuple[ProviderModelView, ...]] = field(
        default_factory=dict
    )
    fail_read: bool = False

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        if self.fail_read:
            raise RuntimeError("catalog unavailable")
        return self.cards

    def list_eligible_default_models(
        self, provider_id: str, *, purpose: str
    ) -> tuple[ProviderModelView, ...]:
        if self.fail_read:
            raise RuntimeError("catalog unavailable")
        assert purpose == "chat"
        return self.eligible_by_provider.get(provider_id, ())


def _env_catalog() -> RuntimeSettingsCatalog:
    return RuntimeSettingsCatalog(
        providers=("openrouter", "ollama"),
        default_provider="openrouter",
        openrouter=OpenRouterSettingsView(
            models=("env-only-model",), default_model="env-only-model"
        ),
        ollama=OllamaSettingsView(
            default_base_url="http://127.0.0.1:11434",
            default_model="llama3",
        ),
        model_settings=(),
        enabled_packs=(),
        constraints=RuntimeConstraints(
            max_input_length=1000,
            max_upload_bytes=1000,
            supported_upload_suffixes=(".md",),
        ),
    )


def test_empty_registry_falls_back_to_catalog() -> None:
    catalog = _env_catalog()
    assert (
        evaluate_preference_pair(
            _FakeRepo(), catalog, "openrouter", "env-only-model"
        )
        is True
    )
    assert catalog_allows_pair(catalog, "openrouter", "env-only-model") is True


def test_registry_authoritative_rejects_env_only_model() -> None:
    repo = _FakeRepo(
        cards=(_card("openrouter"),),
        eligible_by_provider={
            "openrouter": (_model("openrouter", "openai/sql-chat"),)
        },
    )
    assert (
        evaluate_preference_pair(
            repo, _env_catalog(), "openrouter", "env-only-model"
        )
        is False
    )


def test_non_canonical_provider_ids_are_rejected() -> None:
    """Exact catalog provider IDs only — casing/whitespace must not pass (#36)."""
    repo = _FakeRepo(
        cards=(_card("openrouter"),),
        eligible_by_provider={
            "openrouter": (_model("openrouter", "openai/sql-chat"),)
        },
    )
    catalog = _env_catalog()
    assert (
        evaluate_preference_pair(
            repo, catalog, "OpenRouter", "openai/sql-chat"
        )
        is False
    )
    assert (
        evaluate_preference_pair(
            repo, catalog, " openrouter ", "openai/sql-chat"
        )
        is False
    )


def test_eligible_openrouter_and_ollama_pairs() -> None:
    repo = _FakeRepo(
        cards=(_card("openrouter"), _card("ollama")),
        eligible_by_provider={
            "openrouter": (_model("openrouter", "openai/sql-chat"),),
            "ollama": (_model("ollama", "llama3.2"),),
        },
    )
    catalog = _env_catalog()
    assert (
        evaluate_preference_pair(
            repo, catalog, "openrouter", "openai/sql-chat"
        )
        is True
    )
    assert evaluate_preference_pair(repo, catalog, "ollama", "llama3.2") is True
    assert (
        evaluate_preference_pair(repo, catalog, "ollama", "arbitrary-local")
        is False
    )


def test_ineligible_shapes_are_false() -> None:
    chat = _model("openrouter", "chat-a")
    repo = _FakeRepo(
        cards=(_card("openrouter"),),
        eligible_by_provider={"openrouter": (chat,)},
    )
    catalog = _env_catalog()
    # Embedding-only / unverified / unavailable / disabled are not in eligible list.
    assert (
        evaluate_preference_pair(repo, catalog, "openrouter", "embed-only")
        is False
    )
    assert (
        evaluate_preference_pair(repo, catalog, "openrouter", "unverified")
        is False
    )


def test_inactive_provider_and_zero_eligible() -> None:
    catalog = _env_catalog()
    inactive = _FakeRepo(
        cards=(_card("openrouter", status="disabled"),),
        eligible_by_provider={"openrouter": ()},
    )
    assert (
        evaluate_preference_pair(
            inactive, catalog, "openrouter", "openai/sql-chat"
        )
        is False
    )
    zero = _FakeRepo(
        cards=(_card("openrouter"),),
        eligible_by_provider={"openrouter": ()},
    )
    assert (
        evaluate_preference_pair(zero, catalog, "openrouter", "openai/sql-chat")
        is False
    )


def test_registry_read_failure_raises_unavailable() -> None:
    repo = _FakeRepo(cards=(_card("openrouter"),), fail_read=True)
    with pytest.raises(PreferenceEligibilityUnavailableError):
        evaluate_preference_pair(
            repo, _env_catalog(), "openrouter", "openai/sql-chat"
        )


def test_project_marks_stale_pair_unusable() -> None:
    repo = _FakeRepo(
        cards=(_card("openrouter"),),
        eligible_by_provider={
            "openrouter": (_model("openrouter", "openai/sql-chat"),)
        },
    )
    stale = project_preference_pair(
        repo, _env_catalog(), provider="openrouter", model="gone"
    )
    assert stale.provider == "openrouter"
    assert stale.model == "gone"
    assert stale.usable is False
    ok = project_preference_pair(
        repo,
        _env_catalog(),
        provider="openrouter",
        model="openai/sql-chat",
    )
    assert ok.usable is True


def test_require_raises_validation_for_invalid_pair() -> None:
    from application.auth.preference_eligibility import require_preference_pair

    repo = _FakeRepo(
        cards=(_card("openrouter"),),
        eligible_by_provider={
            "openrouter": (_model("openrouter", "openai/sql-chat"),)
        },
    )
    with pytest.raises(ApplicationValidationError):
        require_preference_pair(
            repo, _env_catalog(), "openrouter", "env-only-model"
        )
