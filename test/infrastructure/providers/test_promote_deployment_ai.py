"""Deployment AI promotion seam (#520)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from application.providers.promote_deployment_ai import (
    PromoteDeploymentAi,
    PromoteDeploymentAiError,
    PromotionSettingsDefaults,
)
from domain.providers.profiles import ProfileStatus
from infrastructure.providers.promote_deployment_ai_repo import (
    SqlDeploymentAiPromotionRepository,
)
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_reveal import (
    SqlDeploymentCredentialSecretReveal,
)
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore
from infrastructure.providers.sql_profiles import SqlProfileStore
from infrastructure.providers.sql_store import SqlCredentialStore
from infrastructure.providers.sql_system_ai import SqlSystemAiConfigurationStore


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x66" * 32, key_version=1)


def _defaults() -> PromotionSettingsDefaults:
    return PromotionSettingsDefaults(
        provider_timeout_by_provider={"openrouter": 120.0, "ollama": 60.0},
        ollama_base_url="http://127.0.0.1:11434",
        ollama_default_model="llama3.2",
        ollama_timeout=60.0,
        ollama_probe_timeout=60.0,
    )


def _seed_workspace(
    catalog_path: Path,
    workspace_id: str,
    *,
    chat_provider: str = "openrouter",
    embedding_provider: str = "openrouter",
    secret: str = "test-promote-secret-value",
) -> None:
    crypto = _crypto()
    creds = SqlCredentialStore(catalog_path, workspace_id, crypto=crypto)
    created = creds.insert_active(
        credential_id=f"cred_{workspace_id}",
        provider="openrouter",
        plaintext_secret=secret,
        key_hint="alue",
        created_by="usr_admin",
    )
    profiles = SqlProfileStore(catalog_path, workspace_id)
    chat_credential = None if chat_provider == "ollama" else created.credential_id
    if chat_provider == "ollama":
        profiles.upsert(
            profile_id=f"prof_chat_{workspace_id}",
            purpose="chat",
            provider="ollama",
            model_id="llama3.2",
            base_url="http://127.0.0.1:11434",
            credential_id=None,
            parameters={},
            status=ProfileStatus.ACTIVE,
        )
    else:
        profiles.upsert(
            profile_id=f"prof_chat_{workspace_id}",
            purpose="chat",
            provider=chat_provider,
            model_id="chat-model",
            base_url=None,
            credential_id=chat_credential,
            parameters={},
            status=ProfileStatus.ACTIVE,
        )
    profiles.upsert(
        profile_id=f"prof_embed_{workspace_id}",
        purpose="embedding",
        provider=embedding_provider,
        model_id="embed-model",
        base_url=None,
        credential_id=created.credential_id,
        parameters={},
        status=ProfileStatus.ACTIVE,
    )
    profiles.upsert(
        profile_id=f"prof_rewrite_{workspace_id}",
        purpose="rewrite",
        provider="openrouter",
        model_id="rewrite-model",
        base_url=None,
        credential_id=created.credential_id,
        parameters={},
        status=ProfileStatus.ACTIVE,
    )
    profiles.upsert(
        profile_id=f"prof_judge_{workspace_id}",
        purpose="judge",
        provider="openrouter",
        model_id="judge-model",
        base_url=None,
        credential_id=created.credential_id,
        parameters={},
        status=ProfileStatus.ACTIVE,
    )


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    return tmp_path / "catalog.sqlite"


def test_single_workspace_promotes_chat_embedding_preserves_rewrite_judge(
    catalog_path: Path,
) -> None:
    _seed_workspace(catalog_path, "ws-a")
    repo = SqlDeploymentAiPromotionRepository(catalog_path, crypto=_crypto())
    result = PromoteDeploymentAi(repository=repo).execute(
        from_workspace="ws-a", defaults=_defaults()
    )
    assert result.completed is True
    assert result.configuration_written is True
    assert result.credentials_promoted == 1

    cfg = SqlSystemAiConfigurationStore(catalog_path).get()
    assert cfg is not None
    assert cfg.default_chat_model == "chat-model"
    assert cfg.allowed_chat_models == ("chat-model",)
    assert cfg.embedding_model == "embed-model"
    assert cfg.provider_timeout == 120.0
    assert cfg.ollama_probe_timeout == 60.0

    reveal = SqlDeploymentCredentialSecretReveal(catalog_path, crypto=_crypto())
    assert (
        reveal.reveal_credential(cfg.credential_id or "", expected_provider="openrouter")
        == "test-promote-secret-value"
    )

    # Legacy rewrite/judge remain present and untouched.
    connection = sqlite3.connect(catalog_path)
    try:
        rows = connection.execute(
            "SELECT purpose, status FROM workspace_ai_profiles "
            "WHERE workspace_id = 'ws-a' ORDER BY purpose"
        ).fetchall()
    finally:
        connection.close()
    purposes = {row[0]: row[1] for row in rows}
    assert purposes["rewrite"] == "active"
    assert purposes["judge"] == "active"


def test_multi_workspace_requires_from_workspace(catalog_path: Path) -> None:
    _seed_workspace(catalog_path, "ws-a", secret="test-secret-a-aaaa")
    _seed_workspace(catalog_path, "ws-b", secret="test-secret-b-bbbb")
    repo = SqlDeploymentAiPromotionRepository(catalog_path, crypto=_crypto())
    with pytest.raises(PromoteDeploymentAiError, match="multiple workspace"):
        PromoteDeploymentAi(repository=repo).execute(
            from_workspace=None, defaults=_defaults()
        )


def test_idempotent_same_source_fails_different_source(catalog_path: Path) -> None:
    _seed_workspace(catalog_path, "ws-a")
    _seed_workspace(catalog_path, "ws-b", secret="test-secret-b-bbbb")
    repo = SqlDeploymentAiPromotionRepository(catalog_path, crypto=_crypto())
    first = PromoteDeploymentAi(repository=repo).execute(
        from_workspace="ws-a", defaults=_defaults()
    )
    assert first.already_completed is False
    again = PromoteDeploymentAi(repository=repo).execute(
        from_workspace="ws-a", defaults=_defaults()
    )
    assert again.already_completed is True
    with pytest.raises(PromoteDeploymentAiError, match="different workspace"):
        PromoteDeploymentAi(repository=repo).execute(
            from_workspace="ws-b", defaults=_defaults()
        )
    # No mutation of source.
    state = sqlite3.connect(catalog_path).execute(
        "SELECT source_workspace_id FROM deployment_ai_promotion_state WHERE id = 1"
    ).fetchone()
    assert state[0] == "ws-a"


def test_rejects_non_openrouter_embedding(catalog_path: Path) -> None:
    crypto = _crypto()
    creds = SqlCredentialStore(catalog_path, "ws-a", crypto=crypto)
    openai = creds.insert_active(
        credential_id="cred_openai",
        provider="openai",
        plaintext_secret="test-openai-secret-xxxx",
        key_hint="xxxx",
        created_by="usr_admin",
    )
    openrouter = creds.insert_active(
        credential_id="cred_or",
        provider="openrouter",
        plaintext_secret="test-or-secret-yyyy",
        key_hint="yyyy",
        created_by="usr_admin",
    )
    profiles = SqlProfileStore(catalog_path, "ws-a")
    profiles.upsert(
        profile_id="prof_chat",
        purpose="chat",
        provider="openrouter",
        model_id="chat-model",
        base_url=None,
        credential_id=openrouter.credential_id,
        parameters={},
        status=ProfileStatus.ACTIVE,
    )
    profiles.upsert(
        profile_id="prof_embed",
        purpose="embedding",
        provider="openai",
        model_id="embed-model",
        base_url=None,
        credential_id=openai.credential_id,
        parameters={},
        status=ProfileStatus.ACTIVE,
    )
    repo = SqlDeploymentAiPromotionRepository(catalog_path, crypto=crypto)
    with pytest.raises(PromoteDeploymentAiError, match="not supported"):
        PromoteDeploymentAi(repository=repo).execute(
            from_workspace="ws-a", defaults=_defaults()
        )


def test_empty_legacy_marks_completed_without_config(catalog_path: Path) -> None:
    # Touch migrations via store constructor path.
    SqlDeploymentCredentialStore(catalog_path, crypto=_crypto())
    repo = SqlDeploymentAiPromotionRepository(catalog_path, crypto=_crypto())
    result = PromoteDeploymentAi(repository=repo).execute(
        from_workspace=None, defaults=_defaults()
    )
    assert result.completed is True
    assert result.configuration_written is False
    assert SqlSystemAiConfigurationStore(catalog_path).get() is None
