from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from domain.jira.oauth import DELETE_GRANT, JiraOAuthConnection, JiraOAuthSite
from infrastructure.connectors.jira.sql_oauth import (
    SqlJiraOAuthGrantStore,
    SqlJiraOAuthStateStore,
)


def _connection(**overrides: object) -> JiraOAuthConnection:
    values: dict[str, object] = {
        "access_token": "jira-access-secret",
        "refresh_token": "jira-refresh-secret",
        "access_token_expires_at": 1_700_000_000.0,
        "account_name": "Ada",
        "site": JiraOAuthSite(
            cloud_id="cloud-acme",
            site_url="https://acme.atlassian.net",
            name="Acme",
        ),
        "project_keys": ("ALPHA", "BETA"),
        "last_synced_at": None,
        "last_sync_new": None,
        "last_sync_updated": None,
        "last_sync_unchanged": None,
        "last_sync_removed": None,
        "last_sync_failed": None,
        "reauthorization_required": False,
        "connector_id": "jira_conn_1",
    }
    values.update(overrides)
    return JiraOAuthConnection(**values)  # type: ignore[arg-type]


def test_grant_store_isolates_rows_by_workspace_id(tmp_path: Path) -> None:
    store = SqlJiraOAuthGrantStore(tmp_path / "catalog.sqlite")
    store.save(
        "ws_a",
        _connection(account_name="alice", connector_id="conn_a"),
    )
    store.save(
        "ws_b",
        _connection(account_name="bob", connector_id="conn_b"),
    )

    assert store.load("ws_a").account_name == "alice"
    assert store.load("ws_b").account_name == "bob"
    assert store.clear("ws_a") is True
    assert store.load("ws_a") is None
    assert store.load("ws_b").account_name == "bob"


def test_grant_round_trips_site_projects_and_sync_metadata(tmp_path: Path) -> None:
    store = SqlJiraOAuthGrantStore(tmp_path / "catalog.sqlite")
    saved = store.save(
        "ws_a",
        _connection(
            last_synced_at="2026-01-01T00:00:00Z",
            last_sync_new=1,
            last_sync_updated=2,
            last_sync_unchanged=3,
            last_sync_removed=4,
            last_sync_failed=5,
        ),
    )
    loaded = store.load("ws_a")
    assert loaded is not None
    assert loaded.site == saved.site
    assert loaded.project_keys == ("ALPHA", "BETA")
    assert loaded.last_sync_new == 1
    assert loaded.last_sync_removed == 4
    assert loaded.connector_id == "jira_conn_1"


def test_grant_mutate_none_is_noop_sentinel_deletes(tmp_path: Path) -> None:
    store = SqlJiraOAuthGrantStore(tmp_path / "catalog.sqlite")
    store.save("ws_a", _connection(account_name="ada"))

    assert store.mutate("ws_a", lambda current: None).account_name == "ada"
    assert store.load("ws_a").account_name == "ada"

    assert store.mutate("ws_a", lambda current: DELETE_GRANT) is None
    assert store.load("ws_a") is None


def test_grant_mutate_rolls_back_on_error(tmp_path: Path) -> None:
    store = SqlJiraOAuthGrantStore(tmp_path / "catalog.sqlite")
    store.save("ws_a", _connection(account_name="ada"))

    with pytest.raises(RuntimeError, match="boom"):
        store.mutate(
            "ws_a",
            lambda current: (_ for _ in ()).throw(RuntimeError("boom")),
        )

    loaded = store.load("ws_a")
    assert loaded is not None
    assert loaded.account_name == "ada"
    assert loaded.refresh_token == "jira-refresh-secret"


def test_grant_mutate_refresh_is_atomic_and_preserves_selection(
    tmp_path: Path,
) -> None:
    store = SqlJiraOAuthGrantStore(tmp_path / "catalog.sqlite")
    store.save("ws_a", _connection(project_keys=("ALPHA", "BETA")))

    updated = store.mutate(
        "ws_a",
        lambda current: replace(
            current,
            access_token="jira-refreshed",
            refresh_token="jira-refresh-rotated",
        ),
    )

    assert updated is not None
    assert updated.access_token == "jira-refreshed"
    assert updated.refresh_token == "jira-refresh-rotated"
    assert updated.project_keys == ("ALPHA", "BETA")
    assert updated.site is not None
    assert updated.site.cloud_id == "cloud-acme"
    assert store.load("ws_a").refresh_token == "jira-refresh-rotated"


def test_grant_one_row_per_workspace_updates_in_place(tmp_path: Path) -> None:
    store = SqlJiraOAuthGrantStore(tmp_path / "catalog.sqlite")
    store.save("ws_a", _connection(connector_id="conn_a", account_name="first"))
    store.save("ws_a", _connection(connector_id="conn_a", account_name="second"))

    loaded = store.load("ws_a")
    assert loaded is not None
    assert loaded.account_name == "second"
    assert loaded.connector_id == "conn_a"

    with sqlite3.connect(tmp_path / "catalog.sqlite") as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM jira_oauth_grants WHERE workspace_id = ?",
            ("ws_a",),
        ).fetchone()[0]
    assert count == 1


def test_state_supports_concurrent_flows_and_single_use_consume(
    tmp_path: Path,
) -> None:
    store = SqlJiraOAuthStateStore(tmp_path / "catalog.sqlite", ttl_seconds=600)
    first = store.issue(user_id="usr_a", workspace_id="ws_a")
    second = store.issue(user_id="usr_a", workspace_id="ws_a")

    assert first != second
    assert store.consume(first, user_id="usr_a", workspace_id="ws_a") is True
    assert store.consume(first, user_id="usr_a", workspace_id="ws_a") is False
    assert store.consume(second, user_id="usr_a", workspace_id="ws_a") is True


def test_state_rejects_cross_workspace_without_erasing_rightful_nonce(
    tmp_path: Path,
) -> None:
    store = SqlJiraOAuthStateStore(tmp_path / "catalog.sqlite", ttl_seconds=600)
    nonce = store.issue(user_id="usr_a", workspace_id="ws_a")

    assert store.consume(nonce, user_id="usr_a", workspace_id="ws_b") is False
    assert store.consume(nonce, user_id="usr_other", workspace_id="ws_a") is False
    assert store.consume(nonce, user_id="usr_a", workspace_id="ws_a") is True


def test_unknown_consume_does_not_erase_pending_state(tmp_path: Path) -> None:
    store = SqlJiraOAuthStateStore(tmp_path / "catalog.sqlite", ttl_seconds=600)
    nonce = store.issue(user_id="usr_a", workspace_id="ws_a")

    assert store.consume("unknown", user_id="usr_a", workspace_id="ws_a") is False
    assert store.consume(nonce, user_id="usr_a", workspace_id="ws_a") is True


def test_expired_state_is_rejected(tmp_path: Path) -> None:
    store = SqlJiraOAuthStateStore(tmp_path / "catalog.sqlite", ttl_seconds=-1)
    nonce = store.issue(user_id="usr_a", workspace_id="ws_a")

    assert store.consume(nonce, user_id="usr_a", workspace_id="ws_a") is False


def test_state_persists_digest_not_plaintext_nonce(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlJiraOAuthStateStore(path, ttl_seconds=600)
    nonce = store.issue(user_id="usr_a", workspace_id="ws_a")
    digest = hashlib.sha256(nonce.encode("utf-8")).hexdigest()

    with sqlite3.connect(path) as connection:
        rows = connection.execute(
            "SELECT nonce_digest, user_id, workspace_id FROM jira_oauth_states"
        ).fetchall()

    assert len(rows) == 1
    assert rows[0][0] == digest
    assert all(nonce not in str(cell) for cell in rows[0])
