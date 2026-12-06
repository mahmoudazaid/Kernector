"""SQLite Jira Data Center Hub credential store (#452)."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from domain.jira.data_center_credentials import (
    DELETE_GRANT,
    JiraDataCenterCredential,
    JiraDataCenterSite,
)
from infrastructure.connectors.jira.sql_data_center_credentials import (
    SqlJiraDataCenterCredentialStore,
    jira_dc_credential_exists,
)
from infrastructure.providers.secret_crypto import SecretCrypto

_ACCESS = "dc-access-secret"
_REFRESH = "dc-refresh-secret"
_PAT = "pat-once-only-secret"


def _crypto(key: bytes | None = None, *, version: int = 1) -> SecretCrypto:
    return SecretCrypto(master_key=key or (b"\x42" * 32), key_version=version)


def _assert_no_plaintext_on_disk(path: Path, *secrets: str) -> None:
    """Prove SecretCrypto keeps plaintext out of the live DB file without VACUUM."""
    raw = path.read_bytes()
    for secret in secrets:
        assert secret.encode() not in raw, secret


def _credential(**overrides: object) -> JiraDataCenterCredential:
    values: dict[str, object] = dict(
        credential_type="oauth",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="jira_dc_conn_1",
        access_token=_ACCESS,
        refresh_token=_REFRESH,
        pat=None,
        access_token_expires_at=1_700_000_000.0,
        account_name="Ada",
        site=JiraDataCenterSite(
            instance_id="live-server-id",
            site_url="https://jira.example.com",
            name="Example DC",
        ),
        project_keys=("ALPHA", "BETA"),
        last_synced_at=None,
        last_sync_new=None,
        last_sync_updated=None,
        last_sync_unchanged=None,
        last_sync_removed=None,
        last_sync_failed=None,
        reauthorization_required=False,
    )
    values.update(overrides)
    return JiraDataCenterCredential(**values)  # type: ignore[arg-type]


def test_store_requires_crypto(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="master key"):
        SqlJiraDataCenterCredentialStore(tmp_path / "catalog.sqlite", crypto=None)


def test_grant_store_isolates_rows_by_workspace_id(tmp_path: Path) -> None:
    store = SqlJiraDataCenterCredentialStore(tmp_path / "catalog.sqlite", crypto=_crypto())
    store.save(
        "ws_a",
        _credential(account_name="alice", connector_id="conn_a"),
    )
    store.save(
        "ws_b",
        _credential(
            account_name="bob",
            connector_id="conn_b",
            configured_instance_id="url-bbbbbbbbbbbbbbbb",
        ),
    )

    assert store.load("ws_a").account_name == "alice"
    assert store.load("ws_b").account_name == "bob"
    assert store.clear("ws_a") is True
    assert store.load("ws_a") is None
    assert store.load("ws_b").account_name == "bob"


def test_load_returns_public_view_without_secrets(tmp_path: Path) -> None:
    store = SqlJiraDataCenterCredentialStore(tmp_path / "catalog.sqlite", crypto=_crypto())
    store.save("ws_a", _credential(pat=None))
    view = store.load("ws_a")
    assert view is not None
    assert not hasattr(view, "access_token")
    assert not hasattr(view, "refresh_token")
    assert not hasattr(view, "pat")
    assert view.has_secret is True
    assert "dc-access-secret" not in repr(view)


def test_reveal_returns_plaintext_secrets(tmp_path: Path) -> None:
    store = SqlJiraDataCenterCredentialStore(tmp_path / "catalog.sqlite", crypto=_crypto())
    store.save("ws_a", _credential())
    secrets = store.reveal("ws_a")
    assert secrets is not None
    assert secrets.access_token == _ACCESS
    assert secrets.refresh_token == _REFRESH
    assert secrets.pat is None
    assert _ACCESS not in repr(secrets)


def test_secrets_persisted_as_ciphertext_not_plaintext(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlJiraDataCenterCredentialStore(path, crypto=_crypto())
    store.save("ws_a", _credential())
    with sqlite3.connect(path) as connection:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(jira_dc_credentials)")
        }
        assert "access_token" not in columns
        assert "refresh_token" not in columns
        assert "pat" not in columns
        row = connection.execute(
            "SELECT secret_ciphertext, secret_nonce, encryption_key_version "
            "FROM jira_dc_credentials"
        ).fetchone()
        dump = connection.execute(
            "SELECT CAST(secret_ciphertext AS BLOB) FROM jira_dc_credentials"
        ).fetchone()[0]
    assert row is not None
    ciphertext, nonce, key_version = row
    assert isinstance(ciphertext, (bytes, memoryview)) and bytes(ciphertext)
    assert isinstance(nonce, (bytes, memoryview)) and bytes(nonce)
    assert key_version == 1
    assert _ACCESS.encode() not in bytes(dump)
    assert _REFRESH.encode() not in bytes(dump)
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH)


def test_aad_mismatch_fails_reveal(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlJiraDataCenterCredentialStore(path, crypto=_crypto())
    store.save("ws_a", _credential())
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE jira_dc_credentials SET configured_instance_id = ? "
            "WHERE workspace_id = ?",
            ("url-tampered00000000", "ws_a"),
        )
        connection.commit()
    with pytest.raises(RuntimeError, match="decrypt|AAD|authentication"):
        store.reveal("ws_a")


def test_mutate_rotates_refresh_token_atomically(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlJiraDataCenterCredentialStore(path, crypto=_crypto())
    store.save("ws_a", _credential())
    new_access = "new-access-rotated"
    new_refresh = "new-refresh-rotated"

    updated = store.mutate(
        "ws_a",
        lambda current: None
        if current is None
        else replace(
            current,
            access_token=new_access,
            refresh_token=new_refresh,
        ),
    )
    assert updated is not None
    secrets = store.reveal("ws_a")
    assert secrets is not None
    assert secrets.access_token == new_access
    assert secrets.refresh_token == new_refresh
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH, new_access, new_refresh)


def test_mutate_delete_clears_row(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlJiraDataCenterCredentialStore(path, crypto=_crypto())
    store.save("ws_a", _credential())
    assert store.mutate("ws_a", lambda _current: DELETE_GRANT) is None
    assert store.load("ws_a") is None
    assert store.reveal("ws_a") is None
    with sqlite3.connect(path) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM jira_dc_credentials"
        ).fetchone()[0]
    assert count == 0
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH)


def test_clear_and_reauth_leave_no_plaintext_without_vacuum(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlJiraDataCenterCredentialStore(path, crypto=_crypto())
    store.save("ws_a", _credential(pat=None))
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH)

    store.mutate(
        "ws_a",
        lambda current: None
        if current is None
        else replace(
            current,
            access_token=None,
            refresh_token=None,
            pat=None,
            access_token_expires_at=None,
            reauthorization_required=True,
        ),
    )
    view = store.load("ws_a")
    assert view is not None
    assert view.has_secret is False
    assert view.reauthorization_required is True
    secrets = store.reveal("ws_a")
    assert secrets is not None
    assert secrets.access_token is None
    assert secrets.refresh_token is None
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH)

    assert store.clear("ws_a") is True
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH)


def test_wrong_master_key_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    SqlJiraDataCenterCredentialStore(path, crypto=_crypto()).save("ws_a", _credential())
    other = SqlJiraDataCenterCredentialStore(
        path, crypto=_crypto(b"\x99" * 32, version=1)
    )
    with pytest.raises(RuntimeError, match="decrypt|AAD|authentication"):
        other.reveal("ws_a")
    view = other.load("ws_a")
    assert view is not None
    assert view.has_secret is True
    assert view.account_name == "Ada"
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH)


def test_clear_secrets_without_decrypt_preserves_selection(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    SqlJiraDataCenterCredentialStore(path, crypto=_crypto()).save("ws_a", _credential())
    other = SqlJiraDataCenterCredentialStore(
        path, crypto=_crypto(b"\x99" * 32, version=1)
    )
    view = other.clear_secrets("ws_a")
    assert view is not None
    assert view.has_secret is False
    assert view.reauthorization_required is True
    assert view.project_keys == ("ALPHA", "BETA")
    assert view.connector_id == "jira_dc_conn_1"
    assert view.account_name == "Ada"
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH)


def test_decrypt_failure_does_not_leak_secret_in_logs_or_errors(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "catalog.sqlite"
    caplog.set_level(logging.DEBUG)
    SqlJiraDataCenterCredentialStore(path, crypto=_crypto()).save("ws_a", _credential())
    other = SqlJiraDataCenterCredentialStore(
        path, crypto=_crypto(b"\x11" * 32, version=1)
    )
    with pytest.raises(RuntimeError) as raised:
        other.reveal("ws_a")
    assert _ACCESS not in str(raised.value)
    assert _REFRESH not in str(raised.value)
    assert _ACCESS not in caplog.text
    assert _REFRESH not in caplog.text
    _assert_no_plaintext_on_disk(path, _ACCESS, _REFRESH)


def test_one_active_connection_per_workspace(tmp_path: Path) -> None:
    store = SqlJiraDataCenterCredentialStore(tmp_path / "catalog.sqlite", crypto=_crypto())
    store.save("ws_a", _credential(connector_id="conn_old", account_name="old"))
    store.save(
        "ws_a",
        _credential(
            connector_id="conn_new",
            account_name="new",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
        ),
    )
    view = store.load("ws_a")
    assert view is not None
    assert view.connector_id == "conn_new"
    assert view.account_name == "new"
    with sqlite3.connect(tmp_path / "catalog.sqlite") as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM jira_dc_credentials WHERE workspace_id = ?",
            ("ws_a",),
        ).fetchone()[0]
    assert count == 1


def test_pat_round_trip_via_reveal(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlJiraDataCenterCredentialStore(path, crypto=_crypto())
    store.save(
        "ws_a",
        _credential(
            credential_type="pat",
            access_token=None,
            refresh_token=None,
            pat=_PAT,
        ),
    )
    view = store.load("ws_a")
    assert view is not None
    assert view.credential_type == "pat"
    assert view.has_secret is True
    assert not hasattr(view, "pat")
    assert store.reveal("ws_a").pat == _PAT
    _assert_no_plaintext_on_disk(path, _PAT)


def test_credential_exists_reads_presence_without_crypto(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    assert jira_dc_credential_exists(path, "ws_a") is False

    SqlJiraDataCenterCredentialStore(path, crypto=_crypto()).save("ws_a", _credential())

    assert jira_dc_credential_exists(path, "ws_a") is True
    assert jira_dc_credential_exists(path, "ws_b") is False


def test_credential_exists_fails_closed_when_store_is_unreadable(
    tmp_path: Path,
) -> None:
    unreadable = tmp_path / "catalog.sqlite"
    unreadable.mkdir()

    with pytest.raises(RuntimeError):
        jira_dc_credential_exists(unreadable, "ws_a")
