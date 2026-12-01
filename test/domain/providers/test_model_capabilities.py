"""Model-level capability resolution — never trust client flags (#465)."""

from __future__ import annotations

import pytest

from domain.providers.model_capabilities import resolve_model_capabilities


def test_openrouter_embedding_catalog_marks_known_embedding_model() -> None:
    caps = resolve_model_capabilities(
        "openrouter", "openai/text-embedding-3-small"
    )
    assert caps.capability_status == "verified"
    assert caps.supports_embedding is True
    assert caps.supports_chat is False


def test_openrouter_chat_models_are_never_embedding_capable() -> None:
    for model_id in (
        "anthropic/claude-sonnet-4.5",
        "google/gemini-2.5-flash",
        "openai/gpt-4o-mini",
    ):
        caps = resolve_model_capabilities("openrouter", model_id)
        assert caps.capability_status == "verified"
        assert caps.supports_chat is True
        assert caps.supports_embedding is False


def test_openrouter_does_not_infer_capability_from_vendor_prefix() -> None:
    # openai/ prefix alone must not imply embeddings.
    caps = resolve_model_capabilities("openrouter", "openai/gpt-4o")
    assert caps.supports_embedding is False
    assert caps.supports_chat is True


def test_unknown_openrouter_model_is_unverified_and_not_embedding_defaultable() -> None:
    caps = resolve_model_capabilities("openrouter", "vendor/totally-unknown-model-xyz")
    assert caps.capability_status == "unverified"
    assert caps.supports_embedding is False


def test_ollama_without_discovery_metadata_is_unverified_for_embedding() -> None:
    caps = resolve_model_capabilities("ollama", "nomic-embed-text")
    assert caps.capability_status == "unverified"
    assert caps.supports_embedding is False


def test_ollama_discovery_can_verify_embedding_capability() -> None:
    caps = resolve_model_capabilities(
        "ollama",
        "nomic-embed-text",
        discovery={"supports_chat": False, "supports_embedding": True},
    )
    assert caps.capability_status == "verified"
    assert caps.supports_embedding is True
    assert caps.supports_chat is False


def test_provider_embeddings_support_does_not_make_every_model_embedding() -> None:
    caps = resolve_model_capabilities("openrouter", "anthropic/claude-3.5-sonnet")
    assert caps.supports_embedding is False
