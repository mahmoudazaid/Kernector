"""SQLite SystemAiConfigurationStore adapter (#520)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from domain.providers.system_ai import (
    SystemAiConfiguration,
    canonical_allowed_chat_models_json,
    parse_allowed_chat_models_json,
)
from infrastructure.providers._vault import (
    ensure_migrations,
    now_iso,
    vault_connection,
)


class SystemAiConfigurationStoreError(RuntimeError):
    """SQLite access to system AI configuration failed."""


class SqlSystemAiConfigurationStore:
    """Singleton non-secret System AI configuration persistence."""

    def __init__(self, path: Path) -> None:
        self._path = path
        ensure_migrations(path)

    def get(self) -> SystemAiConfiguration | None:
        with vault_connection(self._path, write=False) as connection:
            try:
                row = connection.execute(
                    "SELECT * FROM system_ai_configuration WHERE id = 1"
                ).fetchone()
            except sqlite3.Error as error:
                raise SystemAiConfigurationStoreError(
                    "could not read system AI configuration"
                ) from error
        if row is None:
            return None
        return _from_row(row)

    def upsert(
        self,
        *,
        primary_provider: str,
        provider_base_url: str | None,
        credential_id: str | None,
        default_chat_model: str,
        allowed_chat_models: Sequence[str],
        embedding_model: str,
        provider_timeout: float,
        ollama_base_url: str | None,
        ollama_default_model: str | None,
        ollama_timeout: float | None,
        ollama_probe_timeout: float | None,
    ) -> SystemAiConfiguration:
        now = now_iso()
        allowed_json = canonical_allowed_chat_models_json(tuple(allowed_chat_models))
        with vault_connection(self._path, write=True) as connection:
            try:
                existing = connection.execute(
                    "SELECT created_at FROM system_ai_configuration WHERE id = 1"
                ).fetchone()
                created_at = existing["created_at"] if existing is not None else now
                connection.execute(
                    "INSERT INTO system_ai_configuration ("
                    "id, primary_provider, provider_base_url, credential_id, "
                    "default_chat_model, allowed_chat_models_json, embedding_model, "
                    "provider_timeout, ollama_base_url, ollama_default_model, "
                    "ollama_timeout, ollama_probe_timeout, created_at, updated_at"
                    ") VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET "
                    "primary_provider = excluded.primary_provider, "
                    "provider_base_url = excluded.provider_base_url, "
                    "credential_id = excluded.credential_id, "
                    "default_chat_model = excluded.default_chat_model, "
                    "allowed_chat_models_json = excluded.allowed_chat_models_json, "
                    "embedding_model = excluded.embedding_model, "
                    "provider_timeout = excluded.provider_timeout, "
                    "ollama_base_url = excluded.ollama_base_url, "
                    "ollama_default_model = excluded.ollama_default_model, "
                    "ollama_timeout = excluded.ollama_timeout, "
                    "ollama_probe_timeout = excluded.ollama_probe_timeout, "
                    "updated_at = excluded.updated_at",
                    (
                        primary_provider,
                        provider_base_url,
                        credential_id,
                        default_chat_model,
                        allowed_json,
                        embedding_model,
                        provider_timeout,
                        ollama_base_url,
                        ollama_default_model,
                        ollama_timeout,
                        ollama_probe_timeout,
                        created_at,
                        now,
                    ),
                )
            except sqlite3.Error as error:
                raise SystemAiConfigurationStoreError(
                    "could not upsert system AI configuration"
                ) from error
            try:
                row = connection.execute(
                    "SELECT * FROM system_ai_configuration WHERE id = 1"
                ).fetchone()
            except sqlite3.Error as error:
                raise SystemAiConfigurationStoreError(
                    "could not read system AI configuration after upsert"
                ) from error
        if row is None:
            raise SystemAiConfigurationStoreError(
                "system AI configuration upsert did not persist"
            )
        return _from_row(row)


def _from_row(row: sqlite3.Row) -> SystemAiConfiguration:
    try:
        allowed = parse_allowed_chat_models_json(row["allowed_chat_models_json"])
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise SystemAiConfigurationStoreError(
            "system AI configuration allowed_chat_models is invalid"
        ) from error
    return SystemAiConfiguration(
        primary_provider=row["primary_provider"],
        provider_base_url=row["provider_base_url"],
        credential_id=row["credential_id"],
        default_chat_model=row["default_chat_model"],
        allowed_chat_models=allowed,
        embedding_model=row["embedding_model"],
        provider_timeout=float(row["provider_timeout"]),
        ollama_base_url=row["ollama_base_url"],
        ollama_default_model=row["ollama_default_model"],
        ollama_timeout=(
            None if row["ollama_timeout"] is None else float(row["ollama_timeout"])
        ),
        ollama_probe_timeout=(
            None
            if row["ollama_probe_timeout"] is None
            else float(row["ollama_probe_timeout"])
        ),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
