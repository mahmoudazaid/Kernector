"""Model capability helpers — OpenRouter no longer uses local allowlists (#533)."""

from __future__ import annotations

from domain.providers.model_capabilities import resolve_model_capabilities


def test_openrouter_without_catalog_evidence_is_unverified() -> None:
    caps = resolve_model_capabilities(
        "openrouter", "openai/text-embedding-3-small"
    )
    assert caps.capability_status == "unverified"
    assert caps.supports_embedding is False
    assert caps.supports_chat is False


def test_openrouter_does_not_infer_capability_from_vendor_prefix() -> None:
    caps = resolve_model_capabilities("openrouter", "openai/gpt-4o")
    assert caps.supports_embedding is False
    assert caps.supports_chat is False
    assert caps.capability_status == "unverified"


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
