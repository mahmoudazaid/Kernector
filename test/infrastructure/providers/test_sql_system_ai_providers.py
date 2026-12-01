"""Provider-first System AI repository (#465 UX)."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.providers.errors import ProfileConflictError, ProfileValidationError
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository


def _repo(path: Path) -> SqlSystemAiProvidersRepository:
    return SqlSystemAiProvidersRepository(
        path, crypto=SecretCrypto(master_key=b"\x77" * 32, key_version=1)
    )


def test_openrouter_and_ollama_can_both_exist(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    openrouter = repo.upsert_openrouter(
        display_name="Company OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-openrouter-secret",
        actor_user_id="usr_admin",
    )
    ollama = repo.upsert_ollama(
        display_name="Local Ollama",
        base_url="http://localhost:11434",
        request_timeout=30,
        probe_timeout=5,
    )
    cards = repo.list_provider_cards()
    assert {c.provider for c in cards} == {"openrouter", "ollama"}
    assert openrouter.display_name == "Company OpenRouter"
    assert openrouter.credential_key_hint == "cret"
    assert openrouter.credential_status == "active"
    assert "sk-openrouter-secret" not in repr(openrouter)
    assert ollama.display_name == "Local Ollama"
    assert ollama.credential_key_hint is None
    assert ollama.base_url == "http://localhost:11434"


def test_disable_then_enable_restores_configured_status(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="sk-openrouter-secret",
        actor_user_id="usr_admin",
    )
    repo.upsert_ollama(
        base_url="http://localhost:11434",
        request_timeout=30,
        probe_timeout=5,
    )
    disabled_or = repo.disable_provider("openrouter")
    disabled_ol = repo.disable_provider("ollama")
    assert disabled_or.status == "disabled"
    assert disabled_ol.status == "disabled"
    enabled_or = repo.enable_provider("openrouter")
    enabled_ol = repo.enable_provider("ollama")
    assert enabled_or.status == "configured"
    assert enabled_or.credential_status == "active"
    assert enabled_ol.status == "configured"


def test_disable_blocked_when_used_by_defaults(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="sk-openrouter-secret",
        actor_user_id="usr_admin",
    )
    repo.add_model(
        "openrouter",
        model_id="openai/gpt-4o-mini",
        display_name=None,
    )
    repo.add_model(
        "openrouter",
        model_id="openai/text-embedding-3-small",
        display_name=None,
    )
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/gpt-4o-mini",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
    )
    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.disable_provider("openrouter")


def test_models_are_provider_scoped_and_via_labeled(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="sk-openrouter-secret",
        actor_user_id="usr_admin",
    )
    model = repo.add_model(
        "openrouter",
        model_id="anthropic/claude-sonnet-4.5",
        display_name="Claude Sonnet 4.5",
    )
    assert model.via_label == "via OpenRouter"
    assert model.model_id == "anthropic/claude-sonnet-4.5"
    assert model.supports_chat is True
    assert model.supports_embedding is False
    assert model.capability_status == "verified"
    listed = repo.list_models("openrouter")
    assert len(listed) == 1

    embed = repo.add_model(
        "openrouter",
        model_id="openai/text-embedding-3-small",
        display_name=None,
    )
    assert embed.supports_embedding is True
    assert embed.capability_status == "verified"
    # Multiple verified embedding models may coexist in the allowlist.
    second = repo.add_model(
        "openrouter",
        model_id="openai/text-embedding-3-large",
        display_name=None,
    )
    assert second.supports_embedding is True
    with pytest.raises(ProfileValidationError, match="embedding"):
        repo.save_defaults(
            chat_provider=None,
            chat_model=None,
            embedding_provider="openrouter",
            embedding_model="anthropic/claude-sonnet-4.5",
        )
    saved = repo.save_defaults(
        chat_provider="openrouter",
        chat_model="anthropic/claude-sonnet-4.5",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
    )
    assert saved.embedding_model == "openai/text-embedding-3-small"
    replaced = repo.save_defaults(
        chat_provider="openrouter",
        chat_model="anthropic/claude-sonnet-4.5",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-large",
    )
    assert replaced.embedding_model == "openai/text-embedding-3-large"
    assert repo.get_defaults().embedding_model == "openai/text-embedding-3-large"
