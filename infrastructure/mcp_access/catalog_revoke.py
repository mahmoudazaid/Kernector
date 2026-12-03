"""Catalog-scoped MCP access revocation across workspaces (#454)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from domain.mcp_access.models import McpAccessProfileStatus
from infrastructure.catalog import _connection
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.mcp_access.sql_store import McpAccessProfileStoreError


def _now() -> str:
    return datetime.now(UTC).isoformat()


class SqlMcpAccessCatalogStore:
    """Revoke MCP access profiles for a user in every workspace."""

    def __init__(self, path: Path) -> None:
        self._path = path
        try:
            apply_migrations(path)
        except CatalogError as error:
            raise McpAccessProfileStoreError(
                f"could not apply MCP access-profile migrations at {path}"
            ) from error

    def revoke_all_for_user(self, user_id: str) -> int:
        """Mark all non-revoked profiles for *user_id* as revoked. Idempotent."""
        if not user_id or not str(user_id).strip():
            return 0
        now = _now()
        try:
            connection = _connection.connect(self._path)
        except sqlite3.Error as error:
            raise McpAccessProfileStoreError(
                f"could not open MCP access-profile store at {self._path}"
            ) from error
        try:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE mcp_access_profiles "
                "SET status = ?, revoked_at = ?, updated_at = ? "
                "WHERE user_id = ? AND status != ?",
                (
                    McpAccessProfileStatus.REVOKED.value,
                    now,
                    now,
                    user_id,
                    McpAccessProfileStatus.REVOKED.value,
                ),
            )
            connection.execute("COMMIT")
            return int(cursor.rowcount)
        except sqlite3.Error as error:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise McpAccessProfileStoreError(
                f"could not revoke MCP profiles for user at {self._path}"
            ) from error
        finally:
            connection.close()
