"""SQLite Jira Data Center Hub OAuth state store (#452)."""

from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

from infrastructure.connectors.jira.sql_data_center_credentials import (
    SqlJiraDataCenterOAuthStateStore,
)


def _store(path: Path, *, ttl: int = 600) -> SqlJiraDataCenterOAuthStateStore:
    return SqlJiraDataCenterOAuthStateStore(path, ttl_seconds=ttl)


def test_issue_stores_hashed_nonce_not_raw(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = store.issue(
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_1",
    )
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
        "url-aaaaaaaaaaaaaaaa",
        "conn_1",
    )
    assert nonce not in dump


def test_consume_is_single_use(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = store.issue(
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_1",
    )
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
            connector_id="conn_1",
        )
        is True
    )
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
            connector_id="conn_1",
        )
        is False
    )


def test_consume_rejects_cross_workspace(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = store.issue(
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_1",
    )
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_b",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
            connector_id="conn_1",
        )
        is False
    )


def test_consume_rejects_cross_instance_or_connector(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = store.issue(
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_1",
    )
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id="url-bbbbbbbbbbbbbbbb",
            connector_id="conn_1",
        )
        is False
    )
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
            connector_id="conn_other",
        )
        is False
    )


def test_consume_rejects_wrong_user(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    nonce = store.issue(
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_1",
    )
    assert (
        store.consume(
            nonce,
            user_id="usr_2",
            workspace_id="ws_a",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
            connector_id="conn_1",
        )
        is False
    )


def test_expired_state_cannot_be_consumed(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite", ttl=1)
    nonce = store.issue(
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_1",
    )
    time.sleep(1.1)
    assert (
        store.consume(
            nonce,
            user_id="usr_1",
            workspace_id="ws_a",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
            connector_id="conn_1",
        )
        is False
    )


def test_clear_for_connection_removes_outstanding_state(tmp_path: Path) -> None:
    store = _store(tmp_path / "catalog.sqlite")
    store.issue(
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_1",
    )
    store.issue(
        user_id="usr_1",
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_2",
    )
    removed = store.clear_for_connection(
        workspace_id="ws_a",
        configured_instance_id="url-aaaaaaaaaaaaaaaa",
        connector_id="conn_1",
    )
    assert removed == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite") as connection:
        remaining = connection.execute(
            "SELECT connector_id FROM jira_dc_oauth_states"
        ).fetchall()
    assert remaining == [("conn_2",)]
