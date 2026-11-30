"""SqlDeploymentCredentialSecretReveal contract (#520)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from domain.providers.errors import (
    CredentialInactiveError,
    CredentialNotFoundError,
    ProfileCredentialError,
)
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_reveal import (
    SqlDeploymentCredentialSecretReveal,
)
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore
from infrastructure.providers.sql_store import SqlCredentialStore


def _key() -> bytes:
    return b"\x44" * 32


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=_key(), key_version=1)


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    return tmp_path / "catalog.sqlite"


@pytest.fixture
def store(catalog_path: Path) -> SqlDeploymentCredentialStore:
    return SqlDeploymentCredentialStore(catalog_path, crypto=_crypto())


@pytest.fixture
def reveal(catalog_path: Path) -> SqlDeploymentCredentialSecretReveal:
    return SqlDeploymentCredentialSecretReveal(catalog_path, crypto=_crypto())


def test_reveal_round_trip(
    store: SqlDeploymentCredentialStore, reveal: SqlDeploymentCredentialSecretReveal
) -> None:
    secret = "test-reveal-round-trip-secret"
    store.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret=secret,
        key_hint="cret",
        created_by="usr_admin",
    )
    assert (
        reveal.reveal_credential("cred_1", expected_provider="openrouter") == secret
    )


def test_reveal_fails_for_missing_disabled_revoked_mismatch(
    store: SqlDeploymentCredentialStore, reveal: SqlDeploymentCredentialSecretReveal
) -> None:
    with pytest.raises(CredentialNotFoundError):
        reveal.reveal_credential("missing", expected_provider="openrouter")
    store.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret="test-disabled-secret-value",
        key_hint="alue",
        created_by="usr_admin",
    )
    with pytest.raises(ProfileCredentialError):
        reveal.reveal_credential("cred_1", expected_provider="openai")
    store.disable_active("openrouter")
    with pytest.raises(CredentialInactiveError):
        reveal.reveal_credential("cred_1", expected_provider="openrouter")


def test_reveal_rejects_legacy_workspace_aad_ciphertext(
    catalog_path: Path, reveal: SqlDeploymentCredentialSecretReveal
) -> None:
    """Legacy workspace envelopes must not decrypt via deployment reveal."""
    workspace = SqlCredentialStore(catalog_path, "ws-a", crypto=_crypto())
    workspace.insert_active(
        credential_id="cred_legacy",
        provider="openrouter",
        plaintext_secret="test-legacy-workspace-secret",
        key_hint="cret",
        created_by="usr_admin",
    )
    # Copy ciphertext into deployment table with same id/provider (malformed for v2 AAD).
    connection = sqlite3.connect(catalog_path)
    try:
        row = connection.execute(
            "SELECT encrypted_secret, nonce, encryption_key_version, key_hint "
            "FROM workspace_ai_credentials WHERE id = ?",
            ("cred_legacy",),
        ).fetchone()
        connection.execute(
            "INSERT INTO deployment_ai_credentials ("
            "id, provider, encrypted_secret, nonce, encryption_key_version, "
            "key_hint, status, created_by, created_at, updated_at, rotated_at"
            ") VALUES (?, 'openrouter', ?, ?, ?, ?, 'active', 'usr_admin', "
            "'t', 't', NULL)",
            ("cred_legacy", row[0], row[1], row[2], row[3]),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(RuntimeError):
        reveal.reveal_credential("cred_legacy", expected_provider="openrouter")
