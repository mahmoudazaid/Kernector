"""Composition wiring for env → deployment AI migration (#466)."""

from __future__ import annotations

from types import SimpleNamespace

from composition.providers import env_ai_migration


def _settings(**overrides: object) -> SimpleNamespace:
    base = SimpleNamespace(
        provider="openrouter",
        openrouter=SimpleNamespace(
            api_key="sk-test",
            base_url="https://openrouter.ai/api/v1",
            timeout=120.0,
            models=("openai/gpt-4o-mini",),
            model="openai/gpt-4o-mini",
            # Runtime Settings value — migration uses the effective model so SQL
            # matches what env embedding resolved to when OpenRouter is storable.
            embedding_model="qwen/qwen3-embedding-8b",
        ),
        ollama=SimpleNamespace(
            base_url=None,
            model=None,
            timeout=120.0,
        ),
        openai=SimpleNamespace(model=None, embedding_model="text-embedding-3-small"),
        anthropic=SimpleNamespace(model=None),
        gemini=SimpleNamespace(model=None, embedding_model="models/gemini-embedding-2"),
        credential_vault=SimpleNamespace(master_key=b"k" * 32, key_version=1),
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_input_uses_effective_settings_embedding_model() -> None:
    request = env_ai_migration._input_from_settings(_settings())  # type: ignore[arg-type]
    assert request.openrouter_embedding_model == "qwen/qwen3-embedding-8b"


def test_input_passes_through_custom_embedding_model() -> None:
    settings = _settings(
        openrouter=SimpleNamespace(
            api_key="sk-test",
            base_url="https://openrouter.ai/api/v1",
            timeout=120.0,
            models=("openai/gpt-4o-mini",),
            model="openai/gpt-4o-mini",
            embedding_model="openai/text-embedding-3-small",
        )
    )
    request = env_ai_migration._input_from_settings(settings)  # type: ignore[arg-type]
    assert request.openrouter_embedding_model == "openai/text-embedding-3-small"
