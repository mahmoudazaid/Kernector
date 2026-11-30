"""SQLite Jira Data Center Hub credential store (#452)."""

from __future__ import annotations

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
)
from infrastructure.providers.secret_crypto import SecretCrypto


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x42" * 32, key_version=1)


def _credential(**overrides: object) -> JiraDataCenterCredential:
    values: dict[str, object] = dict(
        credential_type="oauth",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="jira_dc_conn_1",
        access_token="dc-access-secret",
        refresh_token="dc-refresh-secret",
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
    assert secrets.access_token == "dc-access-secret"
    assert secrets.refresh_token == "dc-refresh-secret"
    assert secrets.pat is None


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
    assert b"dc-access-secret" not in bytes(dump)
    assert b"dc-refresh-secret" not in bytes(dump)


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
    store = SqlJiraDataCenterCredentialStore(tmp_path / "catalog.sqlite", crypto=_crypto())
    store.save("ws_a", _credential())

    updated = store.mutate(
        "ws_a",
        lambda current: None
        if current is None
        else replace(
            current,
            access_token="new-access",
            refresh_token="new-refresh",
        ),
    )
    assert updated is not None
    secrets = store.reveal("ws_a")
    assert secrets is not None
    assert secrets.access_token == "new-access"
    assert secrets.refresh_token == "new-refresh"


def test_mutate_delete_clears_row(tmp_path: Path) -> None:
    store = SqlJiraDataCenterCredentialStore(tmp_path / "catalog.sqlite", crypto=_crypto())
    store.save("ws_a", _credential())
    assert store.mutate("ws_a", lambda _current: DELETE_GRANT) is None
    assert store.load("ws_a") is None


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
    store = SqlJiraDataCenterCredentialStore(tmp_path / "catalog.sqlite", crypto=_crypto())
    store.save(
        "ws_a",
        _credential(
            credential_type="pat",
            access_token=None,
            refresh_token=None,
            pat="pat-once-only",
        ),
    )
    view = store.load("ws_a")
    assert view is not None
    assert view.credential_type == "pat"
    assert view.has_secret is True
    assert store.reveal("ws_a").pat == "pat-once-only"
