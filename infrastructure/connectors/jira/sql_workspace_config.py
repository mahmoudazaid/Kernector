"""SQLite-backed per-workspace Hub Jira configuration store (#567).

Deletion follows sibling Jira tables: no catalog workspace FK; callers that
delete a workspace must also clear this row (store ``delete`` / app cascade).
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from domain.jira.ports import WorkspaceJiraConfigVersionConflictError
from domain.jira.workspace_config import WorkspaceJiraConfig
from infrastructure.catalog._connection import BUSY_TIMEOUT_MS, set_journal_mode
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.catalog.workspace import require_workspace_id

__all__ = [
    "SqlWorkspaceJiraConfigStore",
    "WorkspaceJiraConfigVersionConflictError",
]


def _ensure_migrations(path: Path) -> None:
    try:
        apply_migrations(path)
    except CatalogError as error:
        raise RuntimeError(
            f"could not apply catalog migrations for workspace Jira config at {path}"
        ) from error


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


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _config_from_row(row: sqlite3.Row) -> WorkspaceJiraConfig:
    return WorkspaceJiraConfig(
        workspace_id=str(row["workspace_id"]),
        edition=row["edition"],
        base_url=row["base_url"],
        url_provenance=row["url_provenance"],
        version=int(row["version"]),
    )


class SqlWorkspaceJiraConfigStore:
    """Persist one Hub Jira configuration row per workspace with CAS versions."""

    def __init__(self, path: Path) -> None:
        self._path = path
        _ensure_migrations(path)

    def get(self, workspace_id: str) -> WorkspaceJiraConfig | None:
        """Return the configuration for ``workspace_id``, or ``None`` when absent."""
        workspace_id = require_workspace_id(workspace_id)
        connection = _connect(self._path)
        try:
            row = connection.execute(
                "SELECT workspace_id, edition, base_url, url_provenance, version "
                "FROM workspace_jira_configuration WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchone()
        except sqlite3.Error as error:
            raise RuntimeError(
                f"could not read workspace Jira config at {self._path}"
            ) from error
        finally:
            connection.close()
        if row is None:
            return None
        return _config_from_row(row)

    def save(
        self,
        config: WorkspaceJiraConfig,
        *,
        expected_version: int,
    ) -> WorkspaceJiraConfig:
        """Create or CAS-update the workspace configuration.

        Absent rows are created when ``expected_version == 0`` and initialize
        ``version=1`` so ``0`` always means absent on GET. Existing rows require
        ``expected_version`` to match and increment ``version`` by 1 on success.

        Raises:
            WorkspaceJiraConfigVersionConflictError: Stale ``expected_version``.
            RuntimeError: SQLite access fails.
        """
        if not isinstance(expected_version, int) or isinstance(expected_version, bool):
            raise ValueError("expected_version must be an integer")
        if expected_version < 0:
            raise ValueError("expected_version must be >= 0")
        workspace_id = require_workspace_id(config.workspace_id)
        now = _utc_now()
        connection = _connect(self._path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute(
                "SELECT version FROM workspace_jira_configuration "
                "WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchone()
            if current is None:
                if expected_version != 0:
                    connection.rollback()
                    raise WorkspaceJiraConfigVersionConflictError(
                        f"version conflict: expected {expected_version}, found absent"
                    )
                connection.execute(
                    "INSERT INTO workspace_jira_configuration ("
                    "workspace_id, edition, base_url, url_provenance, version, "
                    "created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, 1, ?, ?)",
                    (
                        workspace_id,
                        config.edition,
                        config.base_url,
                        config.url_provenance,
                        now,
                        now,
                    ),
                )
                new_version = 1
            else:
                found = int(current["version"])
                if found != expected_version:
                    connection.rollback()
                    raise WorkspaceJiraConfigVersionConflictError(
                        f"version conflict: expected {expected_version}, found {found}"
                    )
                new_version = expected_version + 1
                connection.execute(
                    "UPDATE workspace_jira_configuration SET "
                    "edition = ?, base_url = ?, url_provenance = ?, "
                    "version = ?, updated_at = ? "
                    "WHERE workspace_id = ? AND version = ?",
                    (
                        config.edition,
                        config.base_url,
                        config.url_provenance,
                        new_version,
                        now,
                        workspace_id,
                        expected_version,
                    ),
                )
                if connection.execute("SELECT changes()").fetchone()[0] != 1:
                    connection.rollback()
                    raise WorkspaceJiraConfigVersionConflictError(
                        "version conflict during compare-and-swap"
                    )
            connection.commit()
        except WorkspaceJiraConfigVersionConflictError:
            raise
        except sqlite3.Error as error:
            connection.rollback()
            raise RuntimeError(
                f"could not write workspace Jira config at {self._path}"
            ) from error
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return WorkspaceJiraConfig(
            workspace_id=workspace_id,
            edition=config.edition,
            base_url=config.base_url,
            url_provenance=config.url_provenance,
            version=new_version,
        )

    def delete(self, workspace_id: str) -> bool:
        """Remove the configuration row. Return whether a row was deleted."""
        workspace_id = require_workspace_id(workspace_id)
        connection = _connect(self._path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM workspace_jira_configuration WHERE workspace_id = ?",
                (workspace_id,),
            )
            deleted = connection.execute("SELECT changes()").fetchone()[0] == 1
            connection.commit()
        except sqlite3.Error as error:
            connection.rollback()
            raise RuntimeError(
                f"could not delete workspace Jira config at {self._path}"
            ) from error
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return deleted

    def is_backfill_completed(self) -> bool:
        """Return whether the env → workspace Jira oneshot has finished."""
        connection = _connect(self._path)
        try:
            row = connection.execute(
                "SELECT completed FROM workspace_jira_backfill_state WHERE id = 1"
            ).fetchone()
        except sqlite3.Error as error:
            raise RuntimeError(
                f"could not read workspace Jira backfill state at {self._path}"
            ) from error
        finally:
            connection.close()
        return row is not None and int(row["completed"]) == 1

    def discover_workspace_ids(self) -> frozenset[str]:
        """Return workspace ids that already appear in catalog Jira/AI/doc tables."""
        connection = _connect(self._path)
        workspaces: set[str] = set()
        tables = (
            "catalog_documents",
            "jira_oauth_grants",
            "jira_dc_credentials",
            "workspace_ai_credentials",
            "workspace_ai_profiles",
            "workspace_jira_configuration",
        )
        try:
            for table in tables:
                try:
                    rows = connection.execute(
                        f"SELECT DISTINCT workspace_id FROM {table}"
                    ).fetchall()
                except sqlite3.Error:
                    continue
                for row in rows:
                    value = row["workspace_id"]
                    if isinstance(value, str) and value.strip():
                        workspaces.add(value.strip())
        finally:
            connection.close()
        return frozenset(workspaces)

    def seed_configs_and_mark_completed(
        self, configs: tuple[WorkspaceJiraConfig, ...]
    ) -> None:
        """Insert missing configs and mark the oneshot complete in one transaction.

        Existing configuration rows are never overwritten. Failure rolls back both
        inserts and the completion marker.
        """
        now = _utc_now()
        connection = _connect(self._path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            marker = connection.execute(
                "SELECT completed FROM workspace_jira_backfill_state WHERE id = 1"
            ).fetchone()
            if marker is not None and int(marker["completed"]) == 1:
                connection.rollback()
                return
            for config in configs:
                workspace_id = require_workspace_id(config.workspace_id)
                existing = connection.execute(
                    "SELECT 1 FROM workspace_jira_configuration WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchone()
                if existing is not None:
                    continue
                connection.execute(
                    "INSERT INTO workspace_jira_configuration ("
                    "workspace_id, edition, base_url, url_provenance, version, "
                    "created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, 1, ?, ?)",
                    (
                        workspace_id,
                        config.edition,
                        config.base_url,
                        config.url_provenance,
                        now,
                        now,
                    ),
                )
            connection.execute(
                "INSERT INTO workspace_jira_backfill_state ("
                "id, completed, completed_at, updated_at"
                ") VALUES (1, 1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "completed = 1, "
                "completed_at = excluded.completed_at, "
                "updated_at = excluded.updated_at",
                (now, now),
            )
            connection.commit()
        except sqlite3.Error as error:
            connection.rollback()
            raise RuntimeError(
                f"could not seed workspace Jira config backfill at {self._path}"
            ) from error
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
