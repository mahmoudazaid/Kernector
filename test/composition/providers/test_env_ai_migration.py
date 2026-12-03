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
            # Runtime Settings default — must NOT leak into migration input.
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


def test_input_ignores_settings_hardcoded_embedding_default(monkeypatch) -> None:
    monkeypatch.delenv("OPENROUTER_EMBEDDING_MODEL", raising=False)
    request = env_ai_migration._input_from_settings(_settings())  # type: ignore[arg-type]
    assert request.openrouter_embedding_model is None


def test_input_uses_explicit_openrouter_embedding_env(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small")
    request = env_ai_migration._input_from_settings(_settings())  # type: ignore[arg-type]
    assert request.openrouter_embedding_model == "openai/text-embedding-3-small"


def test_input_blank_openrouter_embedding_env_is_none(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_EMBEDDING_MODEL", "  ")
    request = env_ai_migration._input_from_settings(_settings())  # type: ignore[arg-type]
    assert request.openrouter_embedding_model is None
