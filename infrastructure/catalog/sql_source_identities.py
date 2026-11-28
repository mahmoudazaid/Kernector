"""SQLite adapter for the connector source identity map, bound to one workspace."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from domain.knowledge import SourceIdentity, SourceReference
from infrastructure.catalog import _connection
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.catalog.workspace import require_workspace_id

_SELECT_COLUMNS = (
    "source_id, source_type, connector_id, scope, external_id, locator, "
    "state, first_seen_at, last_seen_at, removed_at"
)


class SqlSourceIdentityStore:
    """Persist source identities in SQLite, isolated to one workspace.

    Args:
        path (Path): SQLite database path shared with the document catalog.
        workspace_id (str): Case-sensitive workspace this adapter may see.
    """

    def __init__(self, path: Path, workspace_id: str) -> None:
        self._workspace_id = require_workspace_id(workspace_id)
        self._path = path
        apply_migrations(path)

    def for_connection(self, connector_id: str) -> Sequence[SourceIdentity]:
        """Return active and removed identities for ``connector_id``."""
        with self._connect() as connection:
            try:
                rows = connection.execute(
                    f"SELECT {_SELECT_COLUMNS} FROM source_identities "
                    "WHERE workspace_id = ? AND connector_id = ?",
                    (self._workspace_id, connector_id),
                ).fetchall()
            except sqlite3.Error as error:
                raise CatalogError(
                    f"could not read source identities at {self._path}"
                ) from error
        return tuple(_identity_from_row(row) for row in rows)

    def upsert(self, identity: SourceIdentity) -> None:
        """Insert or replace the identity; preserve ``first_seen_at``.

        Raises:
            CatalogError: SQLite failure, unique-index conflict, or an attempt
                to bind an ``external_id`` already owned by another logical
                reference in this workspace/connection.
        """
        with self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                existing = connection.execute(
                    f"SELECT {_SELECT_COLUMNS} FROM source_identities "
                    "WHERE workspace_id = ? AND source_type = ? AND source_id = ?",
                    (
                        self._workspace_id,
                        identity.reference.source_type,
                        identity.reference.source_id,
                    ),
                ).fetchone()
                if identity.external_id is not None:
                    owner = connection.execute(
                        "SELECT source_type, source_id FROM source_identities "
                        "WHERE workspace_id = ? AND connector_id = ? "
                        "AND external_id = ?",
                        (
                            self._workspace_id,
                            identity.connector_id,
                            identity.external_id,
                        ),
                    ).fetchone()
                    if owner is not None and (
                        str(owner["source_type"]) != identity.reference.source_type
                        or str(owner["source_id"]) != identity.reference.source_id
                    ):
                        raise CatalogError(
                            "external_id is already bound to another source reference"
                        )
                first_seen_at = (
                    str(existing["first_seen_at"])
                    if existing is not None
                    else identity.first_seen_at.isoformat()
                )
                connection.execute(
                    """
                    INSERT INTO source_identities (
                        workspace_id, source_type, source_id, connector_id, scope,
                        external_id, locator, state, first_seen_at, last_seen_at,
                        removed_at
                    ) VALUES (
                        :workspace_id, :source_type, :source_id, :connector_id,
                        :scope, :external_id, :locator, :state, :first_seen_at,
                        :last_seen_at, :removed_at
                    )
                    ON CONFLICT (workspace_id, source_type, source_id) DO UPDATE SET
                        connector_id = excluded.connector_id,
                        scope = excluded.scope,
                        external_id = excluded.external_id,
                        locator = excluded.locator,
                        state = excluded.state,
                        last_seen_at = excluded.last_seen_at,
                        removed_at = excluded.removed_at
                    """,
                    {
                        "workspace_id": self._workspace_id,
                        "source_type": identity.reference.source_type,
                        "source_id": identity.reference.source_id,
                        "connector_id": identity.connector_id,
                        "scope": identity.scope,
                        "external_id": identity.external_id,
                        "locator": identity.locator,
                        "state": identity.state,
                        "first_seen_at": first_seen_at,
                        "last_seen_at": identity.last_seen_at.isoformat(),
                        "removed_at": (
                            None
                            if identity.removed_at is None
                            else identity.removed_at.isoformat()
                        ),
                    },
                )
                connection.commit()
            except CatalogError:
                connection.rollback()
                raise
            except sqlite3.Error as error:
                connection.rollback()
                raise CatalogError(
                    f"could not write source identities at {self._path}"
                ) from error
            except Exception:
                connection.rollback()
                raise

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        try:
            connection = _connection.connect(self._path)
        except sqlite3.Error as error:
            raise CatalogError(
                f"could not open catalog database at {self._path}"
            ) from error
        try:
            yield connection
        finally:
            connection.close()


def _identity_from_row(row: sqlite3.Row) -> SourceIdentity:
    removed_at = row["removed_at"]
    external_id = row["external_id"]
    return SourceIdentity(
        reference=SourceReference(str(row["source_id"]), str(row["source_type"])),
        connector_id=str(row["connector_id"]),
        scope=str(row["scope"]),
        external_id=None if external_id is None else str(external_id),
        locator=str(row["locator"]),
        state=str(row["state"]),  # type: ignore[arg-type]
        first_seen_at=datetime.fromisoformat(str(row["first_seen_at"])),
        last_seen_at=datetime.fromisoformat(str(row["last_seen_at"])),
        removed_at=(
            None if removed_at is None else datetime.fromisoformat(str(removed_at))
        ),
    )
