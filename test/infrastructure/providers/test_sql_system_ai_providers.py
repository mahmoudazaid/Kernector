"""SqlSystemAiProvidersRepository adapter contract (#527)."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.providers.errors import ProfileConflictError, ProfileValidationError
from domain.providers.ports import SystemAiProvidersRepository
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository
from test.infrastructure.providers.system_ai_providers_contract import (
    assert_system_ai_providers_contract,
)


def _repo(path: Path) -> SystemAiProvidersRepository:
    return SqlSystemAiProvidersRepository(
        path, crypto=SecretCrypto(master_key=b"\x77" * 32, key_version=1)
    )


def test_sql_system_ai_providers_satisfies_port_contract(tmp_path: Path) -> None:
    assert_system_ai_providers_contract(_repo(tmp_path / "catalog.sqlite"))


def test_reveal_active_secret_returns_stored_openrouter_key(tmp_path: Path) -> None:
    repo = SqlSystemAiProvidersRepository(
        tmp_path / "catalog.sqlite",
        crypto=SecretCrypto(master_key=b"\x77" * 32, key_version=1),
    )
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="test-openrouter-secret",
        actor_user_id="usr_admin",
    )
    assert repo.reveal_active_secret("openrouter") == "test-openrouter-secret"
    assert repo.reveal_active_secret("ollama") is None


def test_openrouter_and_ollama_can_both_exist(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    openrouter = repo.upsert_openrouter(
        display_name="Company OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="test-openrouter-secret",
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
    assert "test-openrouter-secret" not in repr(openrouter)
    assert ollama.display_name == "Local Ollama"
    assert ollama.credential_key_hint is None
    assert ollama.base_url == "http://localhost:11434"


def test_disable_then_enable_restores_active_status(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="test-openrouter-secret",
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
    assert enabled_or.status == "active"
    assert enabled_or.credential_status == "active"
    assert enabled_ol.status == "active"


def test_disable_blocked_when_used_by_defaults(tmp_path: Path) -> None:
    from domain.providers.model_capabilities import ModelCapability

    repo = _repo(tmp_path / "catalog.sqlite")
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="test-openrouter-secret",
        actor_user_id="usr_admin",
    )
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    seed_catalog_models(
        repo,
        "openrouter",
        [
            ("openai/gpt-4o-mini", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
        enabled=True,
    )
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/gpt-4o-mini",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
    )
    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.disable_provider("openrouter")


def test_revoked_provider_cannot_be_disabled_then_enabled(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    repo.upsert_ollama(
        base_url="http://localhost:11434",
        request_timeout=30,
        probe_timeout=5,
    )
    assert repo.revoke_provider("ollama").status == "revoked"
    with pytest.raises(ProfileValidationError, match="revoked"):
        repo.disable_provider("ollama")
    with pytest.raises(ProfileValidationError, match="revoked"):
        repo.enable_provider("ollama")


def test_revoke_after_disable_revokes_openrouter_credential(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "catalog.sqlite"
    repo = _repo(path)
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="sk-or-test-1234",
        actor_user_id="u1",
    )
    repo.disable_provider("openrouter")
    repo.revoke_provider("openrouter")
    connection = sqlite3.connect(path)
    try:
        status = connection.execute(
            "SELECT status FROM deployment_ai_credentials WHERE provider = ?",
            ("openrouter",),
        ).fetchone()[0]
    finally:
        connection.close()
    assert status == "revoked"
    with pytest.raises(ProfileValidationError, match="revoked"):
        repo.disable_provider("openrouter")
    with pytest.raises(ProfileValidationError, match="revoked"):
        repo.enable_provider("openrouter")


def test_models_are_provider_scoped_and_via_labeled(tmp_path: Path) -> None:
    from domain.providers.model_capabilities import ModelCapability
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    repo = _repo(tmp_path / "catalog.sqlite")
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="test-openrouter-secret",
        actor_user_id="usr_admin",
    )
    seeded = seed_catalog_models(
        repo,
        "openrouter",
        [
            ("anthropic/claude-sonnet-4.5", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
            (
                "openai/text-embedding-3-large",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
        enabled=True,
        display_names={"anthropic/claude-sonnet-4.5": "Claude Sonnet 4.5"},
    )
    by_id = {m.model_id: m for m in seeded}
    model = by_id["anthropic/claude-sonnet-4.5"]
    assert model.via_label == "via OpenRouter"
    assert model.model_id == "anthropic/claude-sonnet-4.5"
    assert model.supports_chat is True
    assert model.supports_embedding is False
    assert model.capability_status == "verified"
    assert model.enabled is True
    assert model.updated_at
    assert len(repo.list_models("openrouter")) == 3
    assert by_id["openai/text-embedding-3-small"].capability_status == "verified"
    assert by_id["openai/text-embedding-3-large"].capability_status == "verified"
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


def _seed_openrouter_chat_and_embed(repo: SystemAiProvidersRepository) -> None:
    from domain.providers.model_capabilities import ModelCapability
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="test-openrouter-secret",
        actor_user_id="usr_admin",
    )
    seed_catalog_models(
        repo,
        "openrouter",
        [
            ("openai/gpt-4o-mini", frozenset({ModelCapability.CHAT})),
            ("anthropic/claude-sonnet-4.5", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
        enabled=True,
    )


def test_save_defaults_omit_preserves_judge_atomically(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    _seed_openrouter_chat_and_embed(repo)
    with_judge = repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/gpt-4o-mini",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
        judge_update=("openrouter", "openai/gpt-4o-mini"),
    )
    assert with_judge.judge_provider == "openrouter"
    assert with_judge.judge_model == "openai/gpt-4o-mini"

    chat_only = repo.save_defaults(
        chat_provider="openrouter",
        chat_model="anthropic/claude-sonnet-4.5",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
        judge_update=None,
    )
    assert chat_only.chat_model == "anthropic/claude-sonnet-4.5"
    assert chat_only.judge_provider == "openrouter"
    assert chat_only.judge_model == "openai/gpt-4o-mini"
    assert repo.get_defaults().judge_model == "openai/gpt-4o-mini"


def test_save_defaults_explicit_clear_judge_preserves_chat(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    _seed_openrouter_chat_and_embed(repo)
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/gpt-4o-mini",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
        judge_update=("openrouter", "openai/gpt-4o-mini"),
    )
    cleared = repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/gpt-4o-mini",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
        judge_update=(None, None),
    )
    assert cleared.judge_provider is None
    assert cleared.judge_model is None
    assert cleared.chat_model == "openai/gpt-4o-mini"
    assert repo.get_defaults().chat_model == "openai/gpt-4o-mini"


def test_ineligible_judge_pair_rejected_without_changing_row(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    _seed_openrouter_chat_and_embed(repo)
    prior = repo.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/gpt-4o-mini",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
        judge_update=("openrouter", "openai/gpt-4o-mini"),
    )
    with pytest.raises(ProfileValidationError):
        repo.save_defaults(
            chat_provider="openrouter",
            chat_model="openai/gpt-4o-mini",
            embedding_provider="openrouter",
            embedding_model="openai/text-embedding-3-small",
            judge_update=("openrouter", "openai/text-embedding-3-small"),
        )
    assert repo.get_defaults() == prior


def test_judge_conflict_blocks_disable_until_cleared_or_reassigned(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    _seed_openrouter_chat_and_embed(repo)
    repo.save_defaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
        judge_update=("openrouter", "openai/gpt-4o-mini"),
    )
    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.disable_provider("openrouter")
    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.set_model_enabled("openrouter", "openai/gpt-4o-mini", enabled=False)

    repo.save_defaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
        judge_update=(None, None),
    )
    assert repo.disable_provider("openrouter").status == "disabled"
    repo.enable_provider("openrouter")
    repo.save_defaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
        judge_update=("openrouter", "anthropic/claude-sonnet-4.5"),
    )
    assert (
        repo.set_model_enabled("openrouter", "openai/gpt-4o-mini", enabled=False).enabled
        is False
    )


def test_stored_ineligible_judge_still_blocks_disable(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "catalog.sqlite")
    _seed_openrouter_chat_and_embed(repo)
    repo.save_defaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
        judge_update=("openrouter", "openai/gpt-4o-mini"),
    )
    # Bypass eligibility by disabling the model while still referenced.
    # Conflict checks use stored reference, not current eligibility.
    import sqlite3

    path = tmp_path / "catalog.sqlite"
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "UPDATE deployment_ai_provider_models SET enabled = 0 "
            "WHERE provider = ? AND model_id = ?",
            ("openrouter", "openai/gpt-4o-mini"),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(ProfileConflictError, match="AI defaults"):
        repo.disable_provider("openrouter")
    repo.save_defaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
        judge_update=(None, None),
    )
    assert repo.disable_provider("openrouter").status == "disabled"
