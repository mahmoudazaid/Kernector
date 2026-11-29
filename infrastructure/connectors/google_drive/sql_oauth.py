"""SQLite-backed Drive OAuth connection and state stores."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from pathlib import Path

from domain.google_drive_oauth import (
    DriveOAuthConnection,
    DriveSelectionItem,
    DriveSyncSnapshot,
    WorkspaceDriveSelection,
)
from infrastructure.catalog._connection import BUSY_TIMEOUT_MS, set_journal_mode
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.catalog.workspace import require_workspace_id

_MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def _ensure_migrations(path: Path) -> None:
    try:
        apply_migrations(path, migrations_dir=_MIGRATIONS)
    except CatalogError as error:
        raise RuntimeError(f"could not apply Drive OAuth migrations at {path}") from error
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


class SqlDriveOAuthConnectionStore:
    """SQLite adapter for company/deployment-owned Drive OAuth connections."""

    def __init__(self, path: Path) -> None:
        self._path = path
        _ensure_migrations(path)

    def load(self, connection_id: str) -> DriveOAuthConnection | None:
        with _connect(self._path) as connection:
            row = connection.execute(
                "SELECT * FROM drive_oauth_connections WHERE connection_id = ?",
                (connection_id,),
            ).fetchone()
        return None if row is None else _connection_from_row(row)

    def list(self) -> tuple[DriveOAuthConnection, ...]:
        with _connect(self._path) as connection:
            rows = connection.execute(
                "SELECT * FROM drive_oauth_connections ORDER BY connection_id"
            ).fetchall()
        return tuple(_connection_from_row(row) for row in rows)

    def save(self, connection: DriveOAuthConnection) -> DriveOAuthConnection:
        with _connect(self._path) as db:
            db.execute(
                "INSERT INTO drive_oauth_connections ("
                "connection_id, refresh_token, access_token, account_email, "
                "account_email_unverified, granted_scopes_json, reauthorization_required"
                ") VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(connection_id) DO UPDATE SET "
                "refresh_token = excluded.refresh_token, "
                "access_token = excluded.access_token, "
                "account_email = excluded.account_email, "
                "account_email_unverified = excluded.account_email_unverified, "
                "granted_scopes_json = excluded.granted_scopes_json, "
                "reauthorization_required = excluded.reauthorization_required",
                (
                    connection.connection_id,
                    connection.refresh_token,
                    connection.access_token,
                    connection.account_email,
                    int(connection.account_email_unverified),
                    json.dumps(sorted(connection.granted_scopes)),
                    int(connection.reauthorization_required),
                ),
            )
        _ensure_private_permissions(self._path)
        loaded = self.load(connection.connection_id)
        if loaded is None:
            raise RuntimeError("Drive OAuth connection save did not persist")
        return loaded

    def clear(self, connection_id: str) -> bool:
        with _connect(self._path) as connection:
            cursor = connection.execute(
                "DELETE FROM drive_oauth_connections WHERE connection_id = ?",
                (connection_id,),
            )
            return cursor.rowcount > 0

    def mutate(self, connection_id: str, mutator) -> DriveOAuthConnection | None:
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM drive_oauth_connections WHERE connection_id = ?",
                (connection_id,),
            ).fetchone()
            current = None if row is None else _connection_from_row(row)
            next_value = mutator(current)
            if next_value is None:
                connection.execute(
                    "DELETE FROM drive_oauth_connections WHERE connection_id = ?",
                    (connection_id,),
                )
                connection.commit()
                return None
            connection.execute(
                "INSERT INTO drive_oauth_connections ("
                "connection_id, refresh_token, access_token, account_email, "
                "account_email_unverified, granted_scopes_json, reauthorization_required"
                ") VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(connection_id) DO UPDATE SET "
                "refresh_token = excluded.refresh_token, "
                "access_token = excluded.access_token, "
                "account_email = excluded.account_email, "
                "account_email_unverified = excluded.account_email_unverified, "
                "granted_scopes_json = excluded.granted_scopes_json, "
                "reauthorization_required = excluded.reauthorization_required",
                (
                    next_value.connection_id,
                    next_value.refresh_token,
                    next_value.access_token,
                    next_value.account_email,
                    int(next_value.account_email_unverified),
                    json.dumps(sorted(next_value.granted_scopes)),
                    int(next_value.reauthorization_required),
                ),
            )
            connection.commit()
        _ensure_private_permissions(self._path)
        return self.load(next_value.connection_id)


class SqlDriveOAuthStateStore:
    """SQLite adapter for single-use Drive OAuth state."""

    def __init__(self, path: Path, *, ttl_seconds: int) -> None:
        self._path = path
        self._ttl_seconds = ttl_seconds
        _ensure_migrations(path)

    def issue(
        self,
        *,
        user_id: str,
        connection_id: str,
        management_context: str,
    ) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM drive_oauth_states WHERE expires_at <= ?",
                (now,),
            )
            connection.execute(
                "INSERT INTO drive_oauth_states ("
                "token, user_id, connection_id, management_context, expires_at"
                ") VALUES (?, ?, ?, ?, ?)",
                (
                    token,
                    user_id,
                    connection_id,
                    management_context,
                    now + self._ttl_seconds,
                ),
            )
            connection.commit()
        _ensure_private_permissions(self._path)
        return token

    def consume(
        self,
        token: str | None,
        *,
        user_id: str,
        connection_id: str,
        management_context: str,
    ) -> bool:
        if not token:
            return False
        now = time.time()
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM drive_oauth_states WHERE expires_at <= ?",
                (now,),
            )
            row = connection.execute(
                "SELECT * FROM drive_oauth_states WHERE token = ?",
                (token,),
            ).fetchone()
            if row is None:
                connection.commit()
                return False
            if (
                row["user_id"] != user_id
                or row["connection_id"] != connection_id
                or row["management_context"] != management_context
            ):
                connection.commit()
                return False
            connection.execute(
                "DELETE FROM drive_oauth_states WHERE token = ?",
                (token,),
            )
            connection.commit()
            return True


class SqlWorkspaceDriveSelectionStore:
    """SQLite adapter for workspace-bound Drive selection/access."""

    def __init__(self, path: Path, workspace_id: str) -> None:
        self._path = path
        self._workspace_id = require_workspace_id(workspace_id)
        _ensure_migrations(path)

    def load(self, connection_id: str) -> WorkspaceDriveSelection | None:
        with _connect(self._path) as connection:
            row = connection.execute(
                "SELECT * FROM workspace_drive_selections "
                "WHERE workspace_id = ? AND connection_id = ?",
                (self._workspace_id, connection_id),
            ).fetchone()
            if row is None:
                return None
            items = connection.execute(
                "SELECT selection_kind, item_id, item_name "
                "FROM workspace_drive_selection_items "
                "WHERE workspace_id = ? AND connection_id = ? "
                "ORDER BY selection_kind, item_id",
                (self._workspace_id, connection_id),
            ).fetchall()
        folders = tuple(
            DriveSelectionItem(id=str(item["item_id"]), name=str(item["item_name"]))
            for item in items
            if item["selection_kind"] == "folder"
        )
        files = tuple(
            DriveSelectionItem(id=str(item["item_id"]), name=str(item["item_name"]))
            for item in items
            if item["selection_kind"] == "file"
        )
        return WorkspaceDriveSelection(
            connection_id=str(row["connection_id"]),
            folders=folders,
            files=files,
            last_sync=_sync_snapshot_from_row(row),
        )

    def save(self, selection: WorkspaceDriveSelection) -> WorkspaceDriveSelection:
        folders = _canonical_items(selection.folders)
        files = _canonical_items(selection.files)
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            snapshot = selection.last_sync
            connection.execute(
                "INSERT INTO workspace_drive_selections ("
                "workspace_id, connection_id, last_synced_at, last_sync_new, "
                "last_sync_updated, last_sync_unchanged, last_sync_failed"
                ") VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(workspace_id, connection_id) DO UPDATE SET "
                "last_synced_at = excluded.last_synced_at, "
                "last_sync_new = excluded.last_sync_new, "
                "last_sync_updated = excluded.last_sync_updated, "
                "last_sync_unchanged = excluded.last_sync_unchanged, "
                "last_sync_failed = excluded.last_sync_failed",
                (
                    self._workspace_id,
                    selection.connection_id,
                    None if snapshot is None else snapshot.synced_at,
                    None if snapshot is None else snapshot.new_count,
                    None if snapshot is None else snapshot.updated_count,
                    None if snapshot is None else snapshot.unchanged_count,
                    None if snapshot is None else snapshot.failed_count,
                ),
            )
            connection.execute(
                "DELETE FROM workspace_drive_selection_items "
                "WHERE workspace_id = ? AND connection_id = ?",
                (self._workspace_id, selection.connection_id),
            )
            for item in folders:
                connection.execute(
                    "INSERT INTO workspace_drive_selection_items ("
                    "workspace_id, connection_id, selection_kind, item_id, item_name"
                    ") VALUES (?, ?, 'folder', ?, ?)",
                    (self._workspace_id, selection.connection_id, item.id, item.name),
                )
            for item in files:
                connection.execute(
                    "INSERT INTO workspace_drive_selection_items ("
                    "workspace_id, connection_id, selection_kind, item_id, item_name"
                    ") VALUES (?, ?, 'file', ?, ?)",
                    (self._workspace_id, selection.connection_id, item.id, item.name),
                )
            connection.commit()
        _ensure_private_permissions(self._path)
        loaded = self.load(selection.connection_id)
        if loaded is None:
            raise RuntimeError("workspace Drive selection save did not persist")
        return loaded

    def clear(self, connection_id: str) -> bool:
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM workspace_drive_selection_items "
                "WHERE workspace_id = ? AND connection_id = ?",
                (self._workspace_id, connection_id),
            )
            cursor = connection.execute(
                "DELETE FROM workspace_drive_selections "
                "WHERE workspace_id = ? AND connection_id = ?",
                (self._workspace_id, connection_id),
            )
            connection.commit()
            return cursor.rowcount > 0


def _connection_from_row(row: sqlite3.Row) -> DriveOAuthConnection:
    raw_scopes = row["granted_scopes_json"]
    try:
        parsed = json.loads(raw_scopes) if isinstance(raw_scopes, str) else []
    except json.JSONDecodeError:
        parsed = []
    scopes = frozenset(
        scope.strip()
        for scope in parsed
        if isinstance(scope, str) and scope.strip()
    )
    return DriveOAuthConnection(
        connection_id=str(row["connection_id"]),
        refresh_token=str(row["refresh_token"]),
        access_token=row["access_token"],
        account_email=row["account_email"],
        account_email_unverified=bool(row["account_email_unverified"]),
        granted_scopes=scopes,
        reauthorization_required=bool(row["reauthorization_required"]),
    )


def _sync_snapshot_from_row(row: sqlite3.Row) -> DriveSyncSnapshot | None:
    synced_at = row["last_synced_at"]
    if synced_at is None:
        return None
    return DriveSyncSnapshot(
        synced_at=str(synced_at),
        new_count=int(row["last_sync_new"]),
        updated_count=int(row["last_sync_updated"]),
        unchanged_count=int(row["last_sync_unchanged"]),
        failed_count=int(row["last_sync_failed"]),
    )


def _canonical_items(
    items: tuple[DriveSelectionItem, ...],
) -> tuple[DriveSelectionItem, ...]:
    deduped: dict[str, DriveSelectionItem] = {}
    for item in items:
        deduped[item.id] = DriveSelectionItem(id=item.id.strip(), name=item.name.strip())
    return tuple(sorted(deduped.values(), key=lambda item: item.id))
