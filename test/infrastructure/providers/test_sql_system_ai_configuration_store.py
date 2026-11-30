"""SqlSystemAiConfigurationStore persistence contract (#520)."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_reveal import (
    SqlDeploymentCredentialSecretReveal,
)
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore
from infrastructure.providers.sql_system_ai import SqlSystemAiConfigurationStore


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x55" * 32, key_version=1)


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    return tmp_path / "catalog.sqlite"


def test_singleton_upsert_and_get(catalog_path: Path) -> None:
    store = SqlSystemAiConfigurationStore(catalog_path)
    created = store.upsert(
        primary_provider="openrouter",
        provider_base_url=None,
        credential_id=None,
        default_chat_model="model-a",
        allowed_chat_models=["model-a"],
        embedding_model="embed-a",
        provider_timeout=120.0,
        ollama_base_url=None,
        ollama_default_model=None,
        ollama_timeout=None,
        ollama_probe_timeout=None,
    )
    assert store.get() == created
    updated = store.upsert(
        primary_provider="ollama",
        provider_base_url="http://127.0.0.1:11434",
        credential_id=None,
        default_chat_model="llama3.2",
        allowed_chat_models=["llama3.2"],
        embedding_model="embed-a",
        provider_timeout=60.0,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_default_model="llama3.2",
        ollama_timeout=60.0,
        ollama_probe_timeout=60.0,
    )
    fetched = store.get()
    assert fetched is not None
    assert fetched.primary_provider == "ollama"
    assert fetched.created_at == created.created_at
    assert fetched.updated_at == updated.updated_at
    assert fetched.allowed_chat_models == ("llama3.2",)


def test_config_readable_after_credential_disable_while_reveal_fails(
    catalog_path: Path,
) -> None:
    creds = SqlDeploymentCredentialStore(catalog_path, crypto=_crypto())
    reveal = SqlDeploymentCredentialSecretReveal(catalog_path, crypto=_crypto())
    created = creds.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret="test-config-disable-secret",
        key_hint="cret",
        created_by="usr_admin",
    )
    cfg_store = SqlSystemAiConfigurationStore(catalog_path)
    cfg_store.upsert(
        primary_provider="openrouter",
        provider_base_url=None,
        credential_id=created.credential_id,
        default_chat_model="model-a",
        allowed_chat_models=["model-a"],
        embedding_model="embed-a",
        provider_timeout=120.0,
        ollama_base_url=None,
        ollama_default_model=None,
        ollama_timeout=None,
        ollama_probe_timeout=None,
    )
    creds.disable_active("openrouter")
    cfg = cfg_store.get()
    assert cfg is not None
    assert cfg.credential_id == "cred_1"
    with pytest.raises(Exception):
        reveal.reveal_credential("cred_1", expected_provider="openrouter")
