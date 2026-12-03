"""SQLite adapter for workspace security audit events (#450)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from domain.auth.audit import AuditAction, AuditEvent, AuditOutcome, AuditResourceKind
from infrastructure.auth.errors import AuthStoreError
from infrastructure.auth.sql_store import SqlAuthStore
from infrastructure.catalog import _connection


class SqlAuditEventStore:
    """Persist and list closed-field workspace audit events."""

    def __init__(self, path: Path) -> None:
        # Apply auth migrations (including 006) via the existing store path.
        SqlAuthStore(path)
        self._path = path

    def append(self, event: AuditEvent) -> None:
        """Insert one audit event. Does not mutate existing rows."""
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_audit_events ("
                    "event_id, actor_user_id, workspace_id, action, "
                    "resource_kind, resource_id, outcome, occurred_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.event_id,
                        event.actor_user_id,
                        event.workspace_id,
                        event.action,
                        event.resource_kind,
                        event.resource_id,
                        event.outcome,
                        event.occurred_at,
                    ),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not append audit event at {self._path}"
                ) from error

    def list_for_workspace(
        self, workspace_id: str, *, limit: int = 50
    ) -> tuple[AuditEvent, ...]:
        """Return newest-first events for *workspace_id* only."""
        if limit < 1:
            raise AuthStoreError("limit must be >= 1")
        with self._connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT event_id, actor_user_id, workspace_id, action, "
                    "resource_kind, resource_id, outcome, occurred_at "
                    "FROM auth_audit_events "
                    "WHERE workspace_id = ? "
                    "ORDER BY occurred_at DESC, seq DESC "
                    "LIMIT ?",
                    (workspace_id, limit),
                ).fetchall()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not list audit events at {self._path}"
                ) from error
        return tuple(
            AuditEvent(
                event_id=row[0],
                actor_user_id=row[1],
                workspace_id=row[2],
                action=cast(AuditAction, row[3]),
                resource_kind=cast(AuditResourceKind, row[4]),
                resource_id=row[5],
                outcome=cast(AuditOutcome, row[6]),
                occurred_at=row[7],
            )
            for row in rows
        )

    @contextmanager
    def _connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        try:
            connection = _connection.connect(self._path)
            connection.execute("PRAGMA foreign_keys = ON")
        except sqlite3.Error as error:
            raise AuthStoreError(
                f"could not open audit store at {self._path}"
            ) from error
        try:
            if write:
                try:
                    connection.execute("BEGIN IMMEDIATE")
                except sqlite3.Error as error:
                    raise AuthStoreError(
                        f"could not begin audit transaction at {self._path}"
                    ) from error
            yield connection
            if write:
                try:
                    connection.commit()
                except sqlite3.Error as error:
                    raise AuthStoreError(
                        f"could not commit audit transaction at {self._path}"
                    ) from error
        except AuthStoreError:
            if write:
                connection.rollback()
            raise
        except Exception:
            if write:
                connection.rollback()
            raise
        finally:
            connection.close()
