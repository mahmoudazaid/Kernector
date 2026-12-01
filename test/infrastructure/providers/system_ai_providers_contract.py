"""Reusable SystemAiProvidersRepository adapter contract (#527/#533)."""

from __future__ import annotations

import pytest

from domain.providers.errors import ProfileConflictError, ProfileValidationError
from domain.providers.model_capabilities import ModelCapability, ProviderModelDescriptor
from domain.providers.ports import SystemAiProvidersRepository
from domain.providers.system_ai_providers import SystemAiDefaults


def _verify_models(
    repo: SystemAiProvidersRepository,
    provider_id: str,
    specs: list[tuple[str, frozenset[ModelCapability]]],
) -> None:
    fingerprint = repo.get_connection_fingerprint(provider_id)
    assert fingerprint is not None
    snapshot = tuple(
        ProviderModelDescriptor(
            provider_id=provider_id,
            model_id=model_id,
            display_name=model_id,
            capabilities=capabilities,
            capability_status="verified",
            source=f"{provider_id}:test",
        )
        for model_id, capabilities in specs
    )
    repo.apply_catalog_refresh(
        provider_id=provider_id,
        snapshot=snapshot,
        verified_at="2026-01-01T00:00:00+00:00",
        expected=fingerprint,
    )


def assert_system_ai_providers_contract(
    repo: SystemAiProvidersRepository,
) -> None:
    """Exercise the public port against a concrete adapter instance."""
    openrouter = repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-openrouter-secret",
        actor_user_id="usr_admin",
    )
    ollama = repo.upsert_ollama(
        base_url="http://localhost:11434",
        request_timeout=30,
        probe_timeout=5,
    )
    cards = repo.list_provider_cards()
    assert {c.provider for c in cards} == {"openrouter", "ollama"}
    assert openrouter.status == "active"
    assert ollama.status == "active"
    assert openrouter.credential_key_hint == "cret"
    assert openrouter.credential_status == "active"
    assert "sk-openrouter-secret" not in repr(openrouter)
    assert ollama.credential_key_hint is None

    model = repo.add_model(
        "openrouter",
        model_id="openai/gpt-4o-mini",
        display_name=None,
    )
    assert model.via_label == "via OpenRouter"
    assert model.model_id == "openai/gpt-4o-mini"
    assert model.enabled is True
    assert model.updated_at
    assert model.capability_status == "unverified"
    assert model.supports_chat is False
    assert model.supports_embedding is False

    embed = repo.add_model(
        "openrouter",
        model_id="openai/text-embedding-3-small",
        display_name=None,
    )
    assert embed.capability_status == "unverified"
    assert embed.supports_embedding is False

    _verify_models(
        repo,
        "openrouter",
        [
            ("openai/gpt-4o-mini", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
    )
    verified_embed = next(
        m
        for m in repo.list_models("openrouter")
        if m.model_id == "openai/text-embedding-3-small"
    )
    assert verified_embed.supports_embedding is True
    assert verified_embed.capability_status == "verified"

    defaults = repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/gpt-4o-mini",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
    )
    assert defaults.chat_provider == "openrouter"
    assert defaults.chat_model == "openai/gpt-4o-mini"
    assert defaults.embedding_provider == "openrouter"
    assert defaults.embedding_model == "openai/text-embedding-3-small"
    assert defaults.configuration_requires_attention is False

    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.disable_provider("openrouter")
    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.revoke_provider("openrouter")
    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.set_model_enabled("openrouter", "openai/gpt-4o-mini", enabled=False)
    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.remove_model("openrouter", "openai/gpt-4o-mini")

    prior = repo.get_defaults()
    with pytest.raises(ProfileValidationError):
        repo.save_defaults(
            chat_provider="ollama",
            chat_model="missing-model",
            embedding_provider="openrouter",
            embedding_model="openai/text-embedding-3-small",
        )
    assert repo.get_defaults() == prior

    repo.add_model(
        "ollama",
        model_id="llama3",
        display_name=None,
    )
    _verify_models(
        repo,
        "ollama",
        [("llama3", frozenset({ModelCapability.CHAT}))],
    )
    repo.save_defaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
    )
    disabled = repo.disable_provider("ollama")
    assert disabled.status == "disabled"
    with pytest.raises(ProfileValidationError, match="disabled"):
        repo.save_defaults(
            chat_provider="ollama",
            chat_model="llama3",
            embedding_provider=None,
            embedding_model=None,
        )
    enabled = repo.enable_provider("ollama")
    assert enabled.status == "active"

    revoked = repo.revoke_provider("ollama")
    assert revoked.status == "revoked"
    got = repo.get_provider_card("ollama")
    assert got is not None
    assert got.status == "revoked"
    with pytest.raises(ProfileValidationError, match="revoked"):
        repo.disable_provider("ollama")
    with pytest.raises(ProfileValidationError, match="revoked"):
        repo.enable_provider("ollama")
    with pytest.raises(ProfileValidationError, match="revoked"):
        repo.save_defaults(
            chat_provider="ollama",
            chat_model="llama3",
            embedding_provider=None,
            embedding_model=None,
        )

    repo.upsert_ollama(
        base_url="http://localhost:11434",
        request_timeout=30,
        probe_timeout=5,
    )
    _verify_models(
        repo,
        "ollama",
        [("llama3", frozenset({ModelCapability.CHAT}))],
    )
    disabled_model = repo.set_model_enabled("ollama", "llama3", enabled=False)
    assert disabled_model.enabled is False
    with pytest.raises(ProfileValidationError, match="disabled"):
        repo.save_defaults(
            chat_provider="ollama",
            chat_model="llama3",
            embedding_provider=None,
            embedding_model=None,
        )
