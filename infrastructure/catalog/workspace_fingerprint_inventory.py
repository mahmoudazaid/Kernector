"""SQL inventory of workspaces needing embedding reindex (#521 / #380)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from domain.knowledge import CatalogStatus
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations


class SqlWorkspaceFingerprintInventory:
    """Compare READY catalog fingerprints against one process-global expected value.

    Chunker settings and embedding identity are deployment/process-global today
    (#380 inputs verified for #521), so a single expected fingerprint is correct.
    READY + NULL/mismatch rules match ``require_ready_processing_fingerprint``.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        apply_migrations(path)

    def workspace_ids_needing_reindex(
        self, current_fingerprint: str
    ) -> tuple[str, ...]:
        try:
            connection = sqlite3.connect(self._path)
            connection.row_factory = sqlite3.Row
            try:
                rows = connection.execute(
                    "SELECT DISTINCT workspace_id FROM catalog_documents "
                    "WHERE status = ? AND ("
                    "processing_fingerprint IS NULL OR processing_fingerprint != ?"
                    ") ORDER BY workspace_id",
                    (CatalogStatus.READY.value, current_fingerprint),
                ).fetchall()
            finally:
                connection.close()
        except sqlite3.Error as error:
            raise CatalogError(
                f"could not inventory fingerprints at {self._path}"
            ) from error
        return tuple(str(row["workspace_id"]) for row in rows)
