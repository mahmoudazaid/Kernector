from __future__ import annotations

import hashlib
import os
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from domain.github.oauth import DELETE_GRANT, GitHubOAuthConnection
from infrastructure.connectors.github.sql_oauth import (
    SqlGitHubOAuthConnectionStore,
    SqlGitHubOAuthStateStore,
)


def _connection(**overrides: object) -> GitHubOAuthConnection:
    values: dict[str, object] = {
        "access_token": "gho-access-secret",
        "refresh_token": "ghr-refresh-secret",
        "account_login": "ada",
        "owner": "octo",
        "repo": "repo",
        "project_owner": "octo",
        "project_number": 7,
        "last_synced_at": None,
        "last_sync_new": None,
        "last_sync_updated": None,
        "last_sync_unchanged": None,
        "last_sync_removed": None,
        "last_sync_failed": None,
        "reauthorization_required": False,
        "connector_id": "ghc_1",
        "repositories": ({"owner": "octo", "repo": "repo"},),
    }
    values.update(overrides)
    return GitHubOAuthConnection(**values)  # type: ignore[arg-type]


def test_connection_store_isolates_rows_by_workspace_id(tmp_path: Path) -> None:
    store = SqlGitHubOAuthConnectionStore(tmp_path / "github.sqlite")
    store.save("ws_a", _connection(account_login="alice", connector_id="ghc_a"))
    store.save("ws_b", _connection(account_login="bob", connector_id="ghc_b"))

    assert store.load("ws_a").account_login == "alice"
    assert store.load("ws_b").account_login == "bob"
    assert store.clear("ws_a") is True
    assert store.load("ws_a") is None
    assert store.load("ws_b").account_login == "bob"


def test_connection_mutate_none_is_noop_sentinel_deletes(tmp_path: Path) -> None:
    store = SqlGitHubOAuthConnectionStore(tmp_path / "github.sqlite")
    store.save("ws_a", _connection(account_login="ada"))

    assert store.mutate("ws_a", lambda current: None).account_login == "ada"
    assert store.load("ws_a").account_login == "ada"

    assert store.mutate("ws_a", lambda current: DELETE_GRANT) is None
    assert store.load("ws_a") is None


def test_connection_mutate_rolls_back_on_error(tmp_path: Path) -> None:
    store = SqlGitHubOAuthConnectionStore(tmp_path / "github.sqlite")
    store.save("ws_a", _connection(account_login="ada"))

    with pytest.raises(RuntimeError, match="boom"):
        store.mutate(
            "ws_a",
            lambda current: (_ for _ in ()).throw(RuntimeError("boom")),
        )

    loaded = store.load("ws_a")
    assert loaded is not None
    assert loaded.account_login == "ada"


def test_connection_mutate_refresh_preserves_repositories(tmp_path: Path) -> None:
    store = SqlGitHubOAuthConnectionStore(tmp_path / "github.sqlite")
    repos = ({"owner": "octo", "repo": "one"}, {"owner": "octo", "repo": "two"})
    store.save("ws_a", _connection(repositories=repos))

    updated = store.mutate(
        "ws_a",
        lambda current: replace(
            current,
            access_token="gho-refreshed",
            refresh_token="ghr-refreshed",
        ),
    )

    assert updated is not None
    assert updated.access_token == "gho-refreshed"
    assert updated.repositories == repos
    assert store.load("ws_a").repositories == repos


def test_connection_sqlite_file_is_owner_readable_only(tmp_path: Path) -> None:
    path = tmp_path / "github.sqlite"
    previous = os.umask(0)
    try:
        SqlGitHubOAuthConnectionStore(path).save("ws_a", _connection())
    finally:
        os.umask(previous)

    assert path.stat().st_mode & 0o777 == 0o600


def test_state_persists_digest_not_plaintext(tmp_path: Path) -> None:
    path = tmp_path / "github.sqlite"
    store = SqlGitHubOAuthStateStore(path, ttl_seconds=600)
    token = store.issue(user_id="usr_a", workspace_id="ws_a")
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()

    # Narrow raw-DB exception: prove plaintext is absent at rest.
    with sqlite3.connect(path) as connection:
        rows = connection.execute(
            "SELECT state_digest, user_id, workspace_id FROM github_oauth_states"
        ).fetchall()

    assert len(rows) == 1
    assert rows[0][0] == digest
    assert token not in {rows[0][0], rows[0][1], rows[0][2]}
    assert all(token not in str(cell) for cell in rows[0])


def test_state_supports_concurrent_flows_and_single_use_consume(tmp_path: Path) -> None:
    store = SqlGitHubOAuthStateStore(tmp_path / "github.sqlite", ttl_seconds=600)
    first = store.issue(user_id="usr_a", workspace_id="ws_a")
    second = store.issue(user_id="usr_a", workspace_id="ws_a")

    assert first != second
    assert store.consume(first, user_id="usr_a", workspace_id="ws_a") is True
    assert store.consume(first, user_id="usr_a", workspace_id="ws_a") is False
    assert store.consume(second, user_id="usr_a", workspace_id="ws_a") is True


def test_state_rejects_cross_workspace_without_erasing_rightful_token(
    tmp_path: Path,
) -> None:
    store = SqlGitHubOAuthStateStore(tmp_path / "github.sqlite", ttl_seconds=600)
    token = store.issue(user_id="usr_a", workspace_id="ws_a")

    assert store.consume(token, user_id="usr_a", workspace_id="ws_b") is False
    assert store.consume(token, user_id="usr_other", workspace_id="ws_a") is False
    assert store.consume(token, user_id="usr_a", workspace_id="ws_a") is True


def test_unknown_consume_does_not_erase_pending_state(tmp_path: Path) -> None:
    store = SqlGitHubOAuthStateStore(tmp_path / "github.sqlite", ttl_seconds=600)
    token = store.issue(user_id="usr_a", workspace_id="ws_a")

    assert store.consume("unknown", user_id="usr_a", workspace_id="ws_a") is False
    assert store.consume(token, user_id="usr_a", workspace_id="ws_a") is True


def test_expired_state_is_rejected(tmp_path: Path) -> None:
    store = SqlGitHubOAuthStateStore(tmp_path / "github.sqlite", ttl_seconds=-1)
    token = store.issue(user_id="usr_a", workspace_id="ws_a")

    assert store.consume(token, user_id="usr_a", workspace_id="ws_a") is False
