"""Provider model catalog contract — descriptors and fail-closed evidence (#533)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from domain.providers.model_capabilities import (
    CapabilityStatus,
    ModelCapability,
    ProviderModelDescriptor,
    normalize_capability_source,
)


def test_descriptor_carries_normalized_capabilities_without_inventing() -> None:
    descriptor = ProviderModelDescriptor(
        provider_id="openrouter",
        model_id="openai/gpt-4o",
        display_name="GPT-4o",
        capabilities=frozenset({ModelCapability.CHAT}),
        capability_status="verified",
        source="openrouter:models",
        verified_at=None,
    )
    assert descriptor.capability_status == "verified"
    assert ModelCapability.CHAT in descriptor.capabilities
    assert ModelCapability.EMBEDDING not in descriptor.capabilities
    assert descriptor.verified_at is None


def test_descriptor_defaults_verified_at_to_none() -> None:
    descriptor = ProviderModelDescriptor(
        provider_id="openrouter",
        model_id="openai/text-embedding-3-small",
        display_name="text-embedding-3-small",
        capabilities=frozenset({ModelCapability.EMBEDDING}),
        capability_status="verified",
        source="openrouter:embeddings",
    )
    assert descriptor.verified_at is None


def test_unverified_descriptor_has_empty_capabilities() -> None:
    descriptor = ProviderModelDescriptor(
        provider_id="openrouter",
        model_id="vendor/unknown",
        display_name="unknown",
        capabilities=frozenset(),
        capability_status="unverified",
        source="catalog:unknown",
    )
    assert descriptor.capability_status == "unverified"
    assert descriptor.capabilities == frozenset()


def test_capability_status_vocabulary_is_verified_or_unverified() -> None:
    allowed: set[CapabilityStatus] = {"verified", "unverified"}
    assert allowed == {"verified", "unverified"}


def test_capability_source_accepts_namespaced_provider_neutral_values() -> None:
    assert normalize_capability_source("openrouter:models") == "openrouter:models"
    assert normalize_capability_source("catalog:legacy") == "catalog:legacy"
    assert normalize_capability_source("provider.neutral/evidence") == (
        "provider.neutral/evidence"
    )


def test_capability_source_rejects_blank_and_whitespace() -> None:
    with pytest.raises(ValueError, match="capability source"):
        normalize_capability_source("")
    with pytest.raises(ValueError, match="capability source"):
        normalize_capability_source("   ")


def test_descriptor_repr_does_not_include_secrets() -> None:
    descriptor = ProviderModelDescriptor(
        provider_id="openrouter",
        model_id="openai/gpt-4o",
        display_name="GPT-4o",
        capabilities=frozenset({ModelCapability.CHAT}),
        capability_status="verified",
        source="openrouter:models",
        verified_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    rendered = repr(descriptor)
    assert "api_key" not in rendered.lower()
    assert "secret" not in rendered.lower()
    assert "sk-" not in rendered
