"""SQL inventory of workspaces needing embedding reindex (#521 / #380)."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection
from pathlib import Path

from domain.knowledge import CatalogStatus
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations


class SqlWorkspaceFingerprintInventory:
    """Compare READY catalog fingerprints against acceptable current values.

    Chunker settings and embedding identity are deployment/process-global today
    (#380 inputs verified for #521), so a single expected profile is correct.
    Callers may pass multiple fingerprints when unset and provider-default base
    URLs are interchangeable (#466). READY + NULL/mismatch rules match
    ``require_ready_processing_fingerprint``.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        apply_migrations(path)

    def workspace_ids_needing_reindex(
        self, acceptable_fingerprints: Collection[str]
    ) -> tuple[str, ...]:
        acceptable = tuple(dict.fromkeys(acceptable_fingerprints))
        if not acceptable:
            raise CatalogError("acceptable fingerprints must not be empty")
        placeholders = ", ".join("?" for _ in acceptable)
        try:
            connection = sqlite3.connect(self._path)
            connection.row_factory = sqlite3.Row
            try:
                rows = connection.execute(
                    "SELECT DISTINCT workspace_id FROM catalog_documents "
                    "WHERE status = ? AND ("
                    "processing_fingerprint IS NULL OR "
                    f"processing_fingerprint NOT IN ({placeholders})"
                    ") ORDER BY workspace_id",
                    (CatalogStatus.READY.value, *acceptable),
                ).fetchall()
            finally:
                connection.close()
        except sqlite3.Error as error:
            raise CatalogError(
                f"could not inventory fingerprints at {self._path}"
            ) from error
        return tuple(str(row["workspace_id"]) for row in rows)
