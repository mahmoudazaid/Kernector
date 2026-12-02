"""SQLite Jira Data Center Hub OAuth state store (#452 / PKCE #348)."""

from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

import pytest

from infrastructure.connectors.jira.sql_data_center_credentials import (
    SqlJiraDataCenterOAuthStateStore,
)
from infrastructure.providers.secret_crypto import SecretCrypto

_VERIFIER = "pkce-verifier-secret-value-aaaa"
_INSTANCE = "url-aaaaaaaaaaaaaaaa"


def _crypto(key: bytes | None = None) -> SecretCrypto:
    return SecretCrypto(master_key=key or (b"\x42" * 32), key_version=1)


def _store(path: Path, *, ttl: int = 600) -> SqlJiraDataCenterOAuthStateStore:
    return SqlJiraDataCenterOAuthStateStore(path, ttl_seconds=ttl, crypto=_crypto())


def _issue(
    store: SqlJiraDataCenterOAuthStateStore,
    *,
    user_id: str = "usr_1",
    workspace_id: str = "ws_a",
    configured_instance_id: str = _INSTANCE,
    connector_id: str = "conn_1",
    code_verifier: str = _VERIFIER,
) -> str:
    return store.issue(
        user_id=user_id,
        workspace_id=workspace_id,
        configured_instance_id=configured_instance_id,
        connector_id=connector_id,
        code_verifier=code_verifier,
    )


def test_issue_and_consume_return_connector_and_pkce_verifier(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = _issue(store)
    consumed = store.consume(
        nonce,
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id=_INSTANCE,
    )
    assert consumed is not None
    assert consumed.connector_id == "conn_1"
    assert consumed.code_verifier == _VERIFIER
    assert consumed.workspace_id == "ws_a"
    with sqlite3.connect(tmp_path / "catalog.sqlite") as connection:
        row = connection.execute(
            "SELECT verifier_ciphertext FROM jira_dc_oauth_states"
        ).fetchone()
        cols = {
            info[1]
            for info in connection.execute("PRAGMA table_info(jira_dc_oauth_states)")
        }
    assert row is None
    assert {
        "verifier_ciphertext",
        "verifier_nonce",
        "encryption_key_version",
    }.issubset(cols)
    raw = (tmp_path / "catalog.sqlite").read_bytes()
    assert _VERIFIER.encode() not in raw


def test_issue_stores_hashed_nonce_not_raw(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = _issue(store)
    digest = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
    with sqlite3.connect(tmp_path / "catalog.sqlite") as connection:
        row = connection.execute(
            "SELECT nonce_digest, user_id, workspace_id, "
            "configured_instance_id, connector_id FROM jira_dc_oauth_states"
        ).fetchone()
        dump = connection.execute(
            "SELECT group_concat(nonce_digest) FROM jira_dc_oauth_states"
        ).fetchone()[0]
    assert row == (
        digest,
        "usr_1",
        "ws_a",
        _INSTANCE,
        "conn_1",
    )
    assert nonce not in dump


def test_consume_rejects_invalid_state(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    _issue(store)
    assert (
        store.consume(
            "not-a-real-state",
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id=_INSTANCE,
        )
        is None
    )


def test_consume_is_single_use(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = _issue(store)
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id=_INSTANCE,
        )
        is not None
    )
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id=_INSTANCE,
        )
        is None
    )


def test_consume_rejects_cross_workspace(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = _issue(store)
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_b",
            configured_instance_id=_INSTANCE,
        )
        is None
    )


def test_consume_rejects_cross_instance(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = _issue(store)
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id="url-bbbbbbbbbbbbbbbb",
        )
        is None
    )


def test_consume_rejects_wrong_user(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = _issue(store)
    assert (
        store.consume(
            nonce,
            user_id="usr_2",
            workspace_id="ws_a",
            configured_instance_id=_INSTANCE,
        )
        is None
    )


def test_expired_state_cannot_be_consumed(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite", ttl=1)
    nonce = _issue(store)
    time.sleep(1.1)
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id=_INSTANCE,
        )
        is None
    )


def test_consumed_transaction_repr_redacts_verifier(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = _issue(store)
    consumed = store.consume(
        nonce,
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id=_INSTANCE,
    )
    assert consumed is not None
    assert _VERIFIER not in repr(consumed)


def test_clear_for_connection_removes_outstanding_state(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    _issue(store, connector_id="conn_1")
    _issue(store, connector_id="conn_2", code_verifier="other-verifier-bbbb")
    removed = store.clear_for_connection(
        workspace_id="ws_a",
        configured_instance_id=_INSTANCE,
        connector_id="conn_1",
    )
    assert removed == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite") as connection:
        remaining = connection.execute(
            "SELECT connector_id FROM jira_dc_oauth_states"
        ).fetchall()
    assert remaining == [("conn_2",)]


def test_store_requires_crypto(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="master key"):
        SqlJiraDataCenterOAuthStateStore(
            tmp_path / "catalog.sqlite", ttl_seconds=600, crypto=None
        )
