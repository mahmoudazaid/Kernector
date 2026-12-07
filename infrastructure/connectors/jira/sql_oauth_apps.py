"""SQLite store for deployment Jira OAuth application non-secret settings (#570)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from domain.jira.oauth_app import JiraOAuthAppConfig, JiraOAuthAppEdition
from infrastructure.catalog._connection import BUSY_TIMEOUT_MS, set_journal_mode
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations

__all__ = ["JiraOAuthAppStoreError", "SqlJiraOAuthAppStore"]


class JiraOAuthAppStoreError(RuntimeError):
    """SQLite access to deployment_jira_oauth_apps failed."""


def _ensure(path: Path) -> None:
    try:
        apply_migrations(path)
    except CatalogError as error:
        raise JiraOAuthAppStoreError(
            f"could not apply Jira OAuth app migrations at {path}"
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


class SqlJiraOAuthAppStore:
    """Persist one non-secret OAuth app row per edition."""

    def __init__(self, path: Path) -> None:
        self._path = path
        _ensure(path)

    def get(self, edition: JiraOAuthAppEdition) -> JiraOAuthAppConfig | None:
        connection = _connect(self._path)
        try:
            row = connection.execute(
                "SELECT edition, client_id, redirect_uri, frontend_redirect, "
                "credential_id, updated_at FROM deployment_jira_oauth_apps "
                "WHERE edition = ?",
                (edition,),
            ).fetchone()
        except sqlite3.Error as error:
            raise JiraOAuthAppStoreError(
                "could not read deployment Jira OAuth app"
            ) from error
        finally:
            connection.close()
        if row is None:
            return None
        return JiraOAuthAppConfig(
            edition=row["edition"],
            client_id=row["client_id"],
            redirect_uri=row["redirect_uri"],
            frontend_redirect=row["frontend_redirect"],
            credential_id=row["credential_id"],
            updated_at=row["updated_at"],
        )

    def upsert(self, config: JiraOAuthAppConfig) -> JiraOAuthAppConfig:
        now = _utc_now()
        connection = _connect(self._path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT created_at FROM deployment_jira_oauth_apps WHERE edition = ?",
                (config.edition,),
            ).fetchone()
            created_at = existing["created_at"] if existing is not None else now
            connection.execute(
                "INSERT INTO deployment_jira_oauth_apps ("
                "edition, client_id, redirect_uri, frontend_redirect, "
                "credential_id, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(edition) DO UPDATE SET "
                "client_id = excluded.client_id, "
                "redirect_uri = excluded.redirect_uri, "
                "frontend_redirect = excluded.frontend_redirect, "
                "credential_id = excluded.credential_id, "
                "updated_at = excluded.updated_at",
                (
                    config.edition,
                    config.client_id,
                    config.redirect_uri,
                    config.frontend_redirect,
                    config.credential_id,
                    created_at,
                    now,
                ),
            )
            connection.execute("COMMIT")
        except sqlite3.Error as error:
            connection.execute("ROLLBACK")
            raise JiraOAuthAppStoreError(
                "could not upsert deployment Jira OAuth app"
            ) from error
        finally:
            connection.close()
        saved = self.get(config.edition)
        if saved is None:
            raise JiraOAuthAppStoreError("Jira OAuth app upsert did not persist")
        return saved
