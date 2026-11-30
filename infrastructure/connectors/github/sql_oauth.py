"""SQLite-backed GitHub OAuth connection and state stores."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from collections.abc import Mapping
from pathlib import Path

from domain.github.oauth import ConnectionStoreDelete, GitHubOAuthConnection
from infrastructure.catalog._connection import BUSY_TIMEOUT_MS, set_journal_mode
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.catalog.workspace import require_workspace_id

_MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def _ensure_migrations(path: Path) -> None:
    try:
        apply_migrations(path, migrations_dir=_MIGRATIONS)
    except CatalogError as error:
        raise RuntimeError(
            f"could not apply GitHub OAuth migrations at {path}"
        ) from error
    _ensure_private_permissions(path)


def _ensure_private_permissions(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        set_journal_mode(connection)
    except Exception:
        connection.close()
        raise
    return connection


def _hash_state(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _parse_repositories(raw: object) -> tuple[Mapping[str, object], ...]:
    if not isinstance(raw, list):
        return ()
    rows: list[Mapping[str, object]] = []
    for item in raw:
        if isinstance(item, dict):
            rows.append(dict(item))
    return tuple(rows)


def _connection_from_row(row: sqlite3.Row) -> GitHubOAuthConnection:
    try:
        repositories_raw = json.loads(row["repositories_json"] or "[]")
    except json.JSONDecodeError:
        repositories_raw = []
    return GitHubOAuthConnection(
        access_token=str(row["access_token"]),
        refresh_token=_optional_str(row["refresh_token"]),
        account_login=_optional_str(row["account_login"]),
        owner=_optional_str(row["owner"]),
        repo=_optional_str(row["repo"]),
        project_owner=_optional_str(row["project_owner"]),
        project_number=_optional_int(row["project_number"]),
        last_synced_at=_optional_str(row["last_synced_at"]),
        last_sync_new=_optional_int(row["last_sync_new"]),
        last_sync_updated=_optional_int(row["last_sync_updated"]),
        last_sync_unchanged=_optional_int(row["last_sync_unchanged"]),
        last_sync_removed=_optional_int(row["last_sync_removed"]),
        last_sync_failed=_optional_int(row["last_sync_failed"]),
        reauthorization_required=bool(row["reauthorization_required"]),
        connector_id=_optional_str(row["connector_id"]),
        repositories=_parse_repositories(repositories_raw),
    )


def _upsert_connection(
    connection: sqlite3.Connection,
    workspace_id: str,
    value: GitHubOAuthConnection,
) -> None:
    connection.execute(
        "INSERT INTO github_oauth_connections ("
        "workspace_id, access_token, refresh_token, account_login, "
        "owner, repo, project_owner, project_number, connector_id, "
        "repositories_json, last_synced_at, last_sync_new, last_sync_updated, "
        "last_sync_unchanged, last_sync_removed, last_sync_failed, "
        "reauthorization_required"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(workspace_id) DO UPDATE SET "
        "access_token = excluded.access_token, "
        "refresh_token = excluded.refresh_token, "
        "account_login = excluded.account_login, "
        "owner = excluded.owner, "
        "repo = excluded.repo, "
        "project_owner = excluded.project_owner, "
        "project_number = excluded.project_number, "
        "connector_id = excluded.connector_id, "
        "repositories_json = excluded.repositories_json, "
        "last_synced_at = excluded.last_synced_at, "
        "last_sync_new = excluded.last_sync_new, "
        "last_sync_updated = excluded.last_sync_updated, "
        "last_sync_unchanged = excluded.last_sync_unchanged, "
        "last_sync_removed = excluded.last_sync_removed, "
        "last_sync_failed = excluded.last_sync_failed, "
        "reauthorization_required = excluded.reauthorization_required",
        (
            workspace_id,
            value.access_token,
            value.refresh_token,
            value.account_login,
            value.owner,
            value.repo,
            value.project_owner,
            value.project_number,
            value.connector_id,
            json.dumps(list(value.repositories)),
            value.last_synced_at,
            value.last_sync_new,
            value.last_sync_updated,
            value.last_sync_unchanged,
            value.last_sync_removed,
            value.last_sync_failed,
            int(value.reauthorization_required),
        ),
    )


class SqlGitHubOAuthConnectionStore:
    """SQLite adapter for workspace-scoped GitHub OAuth grants."""

    def __init__(self, path: Path) -> None:
        self._path = path
        _ensure_migrations(path)

    def load(self, workspace_id: str) -> GitHubOAuthConnection | None:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            row = connection.execute(
                "SELECT * FROM github_oauth_connections WHERE workspace_id = ?",
                (workspace,),
            ).fetchone()
        return None if row is None else _connection_from_row(row)

    def save(
        self, workspace_id: str, connection: GitHubOAuthConnection
    ) -> GitHubOAuthConnection:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as db:
            db.execute("BEGIN IMMEDIATE")
            _upsert_connection(db, workspace, connection)
            db.commit()
        _ensure_private_permissions(self._path)
        loaded = self.load(workspace)
        if loaded is None:
            raise RuntimeError("GitHub OAuth connection save did not persist")
        return loaded

    def clear(self, workspace_id: str) -> bool:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            cursor = connection.execute(
                "DELETE FROM github_oauth_connections WHERE workspace_id = ?",
                (workspace,),
            )
            return cursor.rowcount > 0

    def mutate(self, workspace_id: str, mutator) -> GitHubOAuthConnection | None:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM github_oauth_connections WHERE workspace_id = ?",
                (workspace,),
            ).fetchone()
            current = None if row is None else _connection_from_row(row)
            next_value = mutator(current)
            if next_value is None:
                connection.commit()
                return current
            if isinstance(next_value, ConnectionStoreDelete):
                connection.execute(
                    "DELETE FROM github_oauth_connections WHERE workspace_id = ?",
                    (workspace,),
                )
                connection.commit()
                return None
            _upsert_connection(connection, workspace, next_value)
            connection.commit()
        _ensure_private_permissions(self._path)
        return self.load(workspace)


class SqlGitHubOAuthStateStore:
    """SQLite adapter for hashed, single-use GitHub OAuth state digests."""

    def __init__(self, path: Path, *, ttl_seconds: int) -> None:
        self._path = path
        self._ttl_seconds = ttl_seconds
        _ensure_migrations(path)

    def issue(self, *, user_id: str, workspace_id: str) -> str:
        workspace = require_workspace_id(workspace_id)
        user = user_id.strip()
        if not user:
            raise ValueError("user_id must be non-empty")
        token = secrets.token_urlsafe(32)
        digest = _hash_state(token)
        now = time.time()
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM github_oauth_states WHERE expires_at <= ?",
                (now,),
            )
            connection.execute(
                "INSERT INTO github_oauth_states ("
                "state_digest, user_id, workspace_id, expires_at"
                ") VALUES (?, ?, ?, ?)",
                (digest, user, workspace, now + self._ttl_seconds),
            )
            connection.commit()
        _ensure_private_permissions(self._path)
        return token

    def consume(
        self,
        token: str | None,
        *,
        user_id: str,
        workspace_id: str,
    ) -> bool:
        if not token:
            return False
        workspace = require_workspace_id(workspace_id)
        user = user_id.strip()
        if not user:
            return False
        digest = _hash_state(token)
        now = time.time()
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM github_oauth_states WHERE expires_at <= ?",
                (now,),
            )
            row = connection.execute(
                "SELECT * FROM github_oauth_states WHERE state_digest = ?",
                (digest,),
            ).fetchone()
            if row is None:
                connection.commit()
                return False
            if row["user_id"] != user or row["workspace_id"] != workspace:
                connection.commit()
                return False
            connection.execute(
                "DELETE FROM github_oauth_states WHERE state_digest = ?",
                (digest,),
            )
            connection.commit()
            return True
