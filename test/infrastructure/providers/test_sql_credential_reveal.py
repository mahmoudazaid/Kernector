"""SqlCredentialSecretReveal contract (#461/#464)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from domain.providers.credentials import CredentialStatus
from domain.providers.errors import (
    CredentialInactiveError,
    CredentialNotFoundError,
    ProfileCredentialError,
)
from infrastructure.providers.secret_crypto import SecretCrypto, SecretCryptoError
from infrastructure.providers.sql_reveal import SqlCredentialSecretReveal
from infrastructure.providers.sql_store import SqlCredentialStore


def _key() -> bytes:
    return b"\x22" * 32


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=_key(), key_version=1)


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    return tmp_path / "catalog.sqlite"


@pytest.fixture
def store(catalog_path: Path) -> SqlCredentialStore:
    return SqlCredentialStore(catalog_path, "ws-a", crypto=_crypto())


@pytest.fixture
def reveal(catalog_path: Path) -> SqlCredentialSecretReveal:
    return SqlCredentialSecretReveal(catalog_path, "ws-a", crypto=_crypto())


def test_reveal_credential_round_trip(
    store: SqlCredentialStore, reveal: SqlCredentialSecretReveal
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


def test_reveal_missing_credential_id_fails(
    reveal: SqlCredentialSecretReveal,
) -> None:
    with pytest.raises(CredentialNotFoundError):
        reveal.reveal_credential("cred_missing", expected_provider="openrouter")


def test_reveal_rejects_provider_mismatch(
    store: SqlCredentialStore, reveal: SqlCredentialSecretReveal
) -> None:
    store.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret="test-mismatch-secret-value",
        key_hint="alue",
        created_by="usr_admin",
    )
    with pytest.raises((ProfileCredentialError, CredentialNotFoundError)):
        reveal.reveal_credential("cred_1", expected_provider="openai")


def test_reveal_disabled_fails(
    store: SqlCredentialStore, reveal: SqlCredentialSecretReveal
) -> None:
    store.insert_active(
        credential_id="cred_1",
        provider="openai",
        plaintext_secret="test-disabled-secret-value",
        key_hint="alue",
        created_by="usr_admin",
    )
    store.disable_active("openai")
    with pytest.raises((CredentialInactiveError, CredentialNotFoundError)):
        reveal.reveal_credential("cred_1", expected_provider="openai")


def test_reveal_revoked_fails(
    store: SqlCredentialStore, reveal: SqlCredentialSecretReveal
) -> None:
    store.insert_active(
        credential_id="cred_1",
        provider="anthropic",
        plaintext_secret="test-revoked-secret-value1",
        key_hint="ue1",
        created_by="usr_admin",
    )
    store.revoke_active("anthropic")
    with pytest.raises((CredentialInactiveError, CredentialNotFoundError)):
        reveal.reveal_credential("cred_1", expected_provider="anthropic")


def test_reveal_does_not_follow_rotated_active_by_provider_alone(
    store: SqlCredentialStore,
    reveal: SqlCredentialSecretReveal,
    catalog_path: Path,
) -> None:
    """Profile bound to cred_old must not receive the secret of a new active row."""
    store.insert_active(
        credential_id="cred_old",
        provider="gemini",
        plaintext_secret="test-old-secret-value-aaaa",
        key_hint="aaaa",
        created_by="usr_admin",
    )
    # Simulate rotation that inserts a new active credential id while disabling old.
    store.disable_active("gemini")
    store.insert_active(
        credential_id="cred_new",
        provider="gemini",
        plaintext_secret="test-new-secret-value-bbbb",
        key_hint="bbbb",
        created_by="usr_admin",
    )
    with pytest.raises((CredentialInactiveError, CredentialNotFoundError)):
        reveal.reveal_credential("cred_old", expected_provider="gemini")
    assert (
        reveal.reveal_credential("cred_new", expected_provider="gemini")
        == "test-new-secret-value-bbbb"
    )


def test_reveal_rejects_other_workspace_credential(
    catalog_path: Path, store: SqlCredentialStore
) -> None:
    store.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret="test-ws-isolation-secret",
        key_hint="cret",
        created_by="usr_admin",
    )
    other = SqlCredentialSecretReveal(catalog_path, "ws-b", crypto=_crypto())
    with pytest.raises(CredentialNotFoundError):
        other.reveal_credential("cred_1", expected_provider="openrouter")


def test_after_in_place_rotate_same_id_returns_new_secret(
    store: SqlCredentialStore,
    reveal: SqlCredentialSecretReveal,
) -> None:
    store.insert_active(
        credential_id="cred_1",
        provider="gemini",
        plaintext_secret="test-old-secret-value-aaaa",
        key_hint="aaaa",
        created_by="usr_admin",
    )
    store.rotate_active_secret(
        "gemini", "test-new-secret-value-bbbb", key_hint="bbbb"
    )
    assert (
        reveal.reveal_credential("cred_1", expected_provider="gemini")
        == "test-new-secret-value-bbbb"
    )


def test_store_metadata_still_excludes_plaintext(
    store: SqlCredentialStore, reveal: SqlCredentialSecretReveal
) -> None:
    secret = "test-meta-check-secret-zzzz"
    created = store.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret=secret,
        key_hint="zzzz",
        created_by="usr_admin",
    )
    assert secret not in repr(created)
    assert secret not in repr(store.get_active("openrouter"))
    assert secret not in repr(store.list())
    assert reveal.reveal_credential("cred_1", expected_provider="openrouter") == secret


def test_tampered_ciphertext_fails_closed(
    store: SqlCredentialStore,
    reveal: SqlCredentialSecretReveal,
    catalog_path: Path,
) -> None:
    store.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret="test-tamper-check-secret-1",
        key_hint="et-1",
        created_by="usr_admin",
    )
    connection = sqlite3.connect(catalog_path)
    try:
        blob = connection.execute(
            "SELECT encrypted_secret FROM workspace_ai_credentials WHERE id = ?",
            ("cred_1",),
        ).fetchone()[0]
        tampered = bytes([blob[0] ^ 0xFF]) + blob[1:]
        connection.execute(
            "UPDATE workspace_ai_credentials SET encrypted_secret = ? WHERE id = ?",
            (tampered, "cred_1"),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises((SecretCryptoError, CredentialNotFoundError, RuntimeError)):
        reveal.reveal_credential("cred_1", expected_provider="openrouter")
