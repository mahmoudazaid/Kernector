"""SQLite ProfileStore adapter for workspace AI purpose profiles (#463)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from domain.providers.capabilities import Purpose
from domain.providers.errors import ProfileNotFoundError
from domain.providers.profiles import (
    ProfileStatus,
    WorkspaceAiProfile,
    canonical_parameters_json,
    validate_parameters,
)
from infrastructure.catalog import _connection
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.catalog.workspace import require_workspace_id


class ProfileStoreError(RuntimeError):
    """SQLite access to workspace AI profile tables failed (sanitized)."""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _ensure_migrations(path: Path) -> None:
    try:
        apply_migrations(path)
    except CatalogError as error:
        raise ProfileStoreError(
            f"could not apply workspace AI profile migrations at {path}"
        ) from error


@contextmanager
def _profile_connection(path: Path, *, write: bool) -> Iterator[sqlite3.Connection]:
    try:
        connection = _connection.connect(path)
    except sqlite3.Error as error:
        raise ProfileStoreError(f"could not open profile store at {path}") from error
    begin = "BEGIN IMMEDIATE" if write else "BEGIN"
    try:
        connection.execute(begin)
    except sqlite3.Error as error:
        connection.close()
        raise ProfileStoreError("could not begin profile store transaction") from error
    try:
        yield connection
    except Exception:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    else:
        connection.execute("COMMIT")
    finally:
        connection.close()


def _profile_from_row(row: sqlite3.Row) -> WorkspaceAiProfile:
    try:
        raw_parameters = json.loads(row["parameters_json"])
    except (TypeError, json.JSONDecodeError) as error:
        raise ProfileStoreError("malformed profile parameters_json") from error
    if not isinstance(raw_parameters, dict):
        raise ProfileStoreError("malformed profile parameters_json")
    try:
        parameters = validate_parameters(row["provider"], raw_parameters)
        status = ProfileStatus(row["status"])
        purpose = row["purpose"]
        if purpose not in {"chat", "rewrite", "embedding", "judge"}:
            raise ProfileStoreError("malformed profile purpose")
    except Exception as error:
        if isinstance(error, ProfileStoreError):
            raise
        raise ProfileStoreError("malformed profile row") from error
    return WorkspaceAiProfile(
        profile_id=row["id"],
        workspace_id=row["workspace_id"],
        purpose=purpose,
        provider=row["provider"],
        model_id=row["model_id"],
        base_url=row["base_url"],
        credential_id=row["credential_id"],
        parameters=parameters,
        status=status,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class SqlProfileStore:
    """Workspace-bound non-secret AI purpose profile persistence."""

    def __init__(self, path: Path, workspace_id: str) -> None:
        self._workspace_id = require_workspace_id(workspace_id)
        self._path = path
        _ensure_migrations(path)

    @property
    def workspace_id(self) -> str:
        return self._workspace_id

    def upsert(
        self,
        *,
        profile_id: str,
        purpose: Purpose,
        provider: str,
        model_id: str,
        base_url: str | None,
        credential_id: str | None,
        parameters: Mapping[str, object],
        status: ProfileStatus,
        workspace_id: str | None = None,
    ) -> WorkspaceAiProfile:
        if workspace_id is not None and workspace_id != self._workspace_id:
            raise ProfileStoreError("workspace_id does not match store binding")
        normalized = validate_parameters(provider, parameters)
        parameters_json = canonical_parameters_json(normalized)
        now = _now_iso()
        with _profile_connection(self._path, write=True) as connection:
            existing = connection.execute(
                "SELECT id, created_at FROM workspace_ai_profiles "
                "WHERE workspace_id = ? AND purpose = ?",
                (self._workspace_id, purpose),
            ).fetchone()
            if existing is not None:
                stored_id = existing["id"]
                created_at = existing["created_at"]
            else:
                stored_id = profile_id
                created_at = now
            try:
                connection.execute(
                    "INSERT INTO workspace_ai_profiles ("
                    "id, workspace_id, purpose, provider, model_id, base_url, "
                    "credential_id, parameters_json, status, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (workspace_id, purpose) DO UPDATE SET "
                    "provider = excluded.provider, "
                    "model_id = excluded.model_id, "
                    "base_url = excluded.base_url, "
                    "credential_id = excluded.credential_id, "
                    "parameters_json = excluded.parameters_json, "
                    "status = excluded.status, "
                    "updated_at = excluded.updated_at",
                    (
                        stored_id,
                        self._workspace_id,
                        purpose,
                        provider,
                        model_id,
                        base_url,
                        credential_id,
                        parameters_json,
                        status.value,
                        created_at,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise ProfileStoreError(
                    "could not upsert workspace AI profile"
                ) from error
            except sqlite3.Error as error:
                raise ProfileStoreError(
                    "could not upsert workspace AI profile"
                ) from error
        profile = self.get(purpose)
        if profile is None:
            raise ProfileStoreError("profile upsert did not persist")
        return profile

    def get(self, purpose: Purpose) -> WorkspaceAiProfile | None:
        with _profile_connection(self._path, write=False) as connection:
            row = connection.execute(
                "SELECT * FROM workspace_ai_profiles "
                "WHERE workspace_id = ? AND purpose = ?",
                (self._workspace_id, purpose),
            ).fetchone()
        return None if row is None else _profile_from_row(row)

    def get_by_id(self, profile_id: str) -> WorkspaceAiProfile | None:
        with _profile_connection(self._path, write=False) as connection:
            row = connection.execute(
                "SELECT * FROM workspace_ai_profiles "
                "WHERE workspace_id = ? AND id = ?",
                (self._workspace_id, profile_id),
            ).fetchone()
        return None if row is None else _profile_from_row(row)

    def list(self) -> tuple[WorkspaceAiProfile, ...]:
        with _profile_connection(self._path, write=False) as connection:
            rows = connection.execute(
                "SELECT * FROM workspace_ai_profiles "
                "WHERE workspace_id = ? ORDER BY purpose, id",
                (self._workspace_id,),
            ).fetchall()
        return tuple(_profile_from_row(row) for row in rows)

    def disable(self, purpose: Purpose) -> WorkspaceAiProfile:
        now = _now_iso()
        with _profile_connection(self._path, write=True) as connection:
            try:
                cursor = connection.execute(
                    "UPDATE workspace_ai_profiles SET status = ?, updated_at = ? "
                    "WHERE workspace_id = ? AND purpose = ?",
                    (
                        ProfileStatus.DISABLED.value,
                        now,
                        self._workspace_id,
                        purpose,
                    ),
                )
            except sqlite3.Error as error:
                raise ProfileStoreError(
                    "could not disable workspace AI profile"
                ) from error
            if cursor.rowcount != 1:
                raise ProfileNotFoundError("profile not found")
        profile = self.get(purpose)
        if profile is None:
            raise ProfileStoreError("profile disable did not persist")
        return profile
