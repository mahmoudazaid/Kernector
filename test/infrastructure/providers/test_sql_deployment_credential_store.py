"""SqlDeploymentCredentialStore persistence contract (#520)."""

from __future__ import annotations

import sqlite3
from dataclasses import astuple
from pathlib import Path

import pytest

from domain.providers.credentials import CredentialStatus, DeploymentCredential
from domain.providers.errors import CredentialConflictError, CredentialNotFoundError
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore


def _key() -> bytes:
    return b"\x33" * 32


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=_key(), key_version=1)


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    return tmp_path / "catalog.sqlite"


@pytest.fixture
def store(catalog_path: Path) -> SqlDeploymentCredentialStore:
    return SqlDeploymentCredentialStore(catalog_path, crypto=_crypto())


def _insert(
    store: SqlDeploymentCredentialStore,
    *,
    credential_id: str = "cred_1",
    provider: str = "openrouter",
    secret: str = "test-super-secret-value",
    key_hint: str = "alue",
    created_by: str = "usr_admin",
) -> DeploymentCredential:
    return store.insert_active(
        credential_id=credential_id,
        provider=provider,
        plaintext_secret=secret,
        key_hint=key_hint,
        created_by=created_by,
    )


def test_insert_and_get_active_return_metadata_only(
    store: SqlDeploymentCredentialStore,
) -> None:
    created = _insert(store)
    assert created.status == CredentialStatus.ACTIVE
    assert created.provider == "openrouter"
    assert created.key_hint == "alue"
    assert not hasattr(created, "workspace_id")
    assert "test-super-secret-value" not in repr(created)
    assert "test-super-secret-value" not in astuple(created)
    assert store.get_active("openrouter") == created


def test_ciphertext_not_plaintext_at_rest(
    store: SqlDeploymentCredentialStore, catalog_path: Path
) -> None:
    secret = "test-super-secret-value"
    _insert(store, secret=secret)
    connection = sqlite3.connect(catalog_path)
    try:
        row = connection.execute(
            "SELECT encrypted_secret, nonce FROM deployment_ai_credentials WHERE id = ?",
            ("cred_1",),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None
    encrypted, nonce = row
    assert bytes(encrypted) != secret.encode("utf-8")
    assert secret.encode("utf-8") not in bytes(encrypted)
    assert len(bytes(nonce)) == 12


def test_duplicate_active_raises_conflict(store: SqlDeploymentCredentialStore) -> None:
    _insert(store)
    with pytest.raises(CredentialConflictError):
        _insert(store, credential_id="cred_2", secret="another-secret-value")


def test_replace_and_rotate(store: SqlDeploymentCredentialStore) -> None:
    _insert(store)
    replaced = store.replace_active_secret(
        "openrouter", "test-replacement-secret-xx", key_hint="t-xx"
    )
    assert replaced.rotated_at is None
    rotated = store.rotate_active_secret(
        "openrouter", "test-rotated-secret-value", key_hint="alue"
    )
    assert rotated.rotated_at is not None


def test_disable_and_revoke(store: SqlDeploymentCredentialStore) -> None:
    _insert(store)
    disabled = store.disable_active("openrouter")
    assert disabled.status == CredentialStatus.DISABLED
    assert store.get_active("openrouter") is None
    assert store.get("cred_1") is not None
    with pytest.raises(CredentialNotFoundError):
        store.revoke_active("openrouter")
    _insert(store, credential_id="cred_2", secret="second-active-secret-xx")
    revoked = store.revoke_active("openrouter")
    assert revoked.status == CredentialStatus.REVOKED


def test_one_active_per_provider_across_deployment(
    catalog_path: Path,
) -> None:
    store = SqlDeploymentCredentialStore(catalog_path, crypto=_crypto())
    _insert(store)
    with pytest.raises(CredentialConflictError):
        store.insert_active(
            credential_id="cred_other",
            provider="openrouter",
            plaintext_secret="other-secret-value-zzzz",
            key_hint="zzzz",
            created_by="usr_admin",
        )
