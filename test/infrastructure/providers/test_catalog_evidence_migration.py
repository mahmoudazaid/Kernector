"""Migration 023 fail-closed catalog evidence from #527 schema 022."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.providers._vault import encrypt_deployment_secret, now_iso
from infrastructure.providers.secret_crypto import SecretCrypto

_SHIPPED = (
    Path(__file__).resolve().parents[3]
    / "infrastructure"
    / "catalog"
    / "migrations"
)


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x77" * 32, key_version=1)


def _copy_migrations_through(dest: Path, *, max_version: int) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for file_path in sorted(_SHIPPED.glob("*.sql")):
        number = int(file_path.name.split("_", 1)[0])
        if number <= max_version:
            shutil.copy(file_path, dest / file_path.name)


def _schema_version(path: Path) -> int:
    connection = sqlite3.connect(path)
    try:
        row = connection.execute("SELECT version FROM schema_version").fetchone()
        return int(row[0]) if row else 0
    finally:
        connection.close()


def _fk_violations(path: Path) -> list[tuple]:
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        return list(connection.execute("PRAGMA foreign_key_check").fetchall())
    finally:
        connection.close()


def _seed_022_registry(path: Path, crypto: SecretCrypto) -> None:
    stamp = now_iso()
    credential_id = "cred_or_1"
    envelope = encrypt_deployment_secret(
        crypto,
        "sk-openrouter-secret",
        credential_id=credential_id,
        provider="openrouter",
    )
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "INSERT INTO deployment_ai_credentials ("
            "id, provider, encrypted_secret, nonce, encryption_key_version, "
            "key_hint, status, created_by, created_at, updated_at, rotated_at"
            ") VALUES (?, 'openrouter', ?, ?, ?, 'cret', 'active', 'u1', ?, ?, NULL)",
            (
                credential_id,
                envelope.ciphertext,
                envelope.nonce,
                envelope.key_version,
                stamp,
                stamp,
            ),
        )
        connection.execute(
            "INSERT INTO deployment_ai_provider_connections ("
            "provider, display_name, base_url, request_timeout, probe_timeout, "
            "status, created_at, updated_at"
            ") VALUES ('openrouter', 'OpenRouter', 'https://openrouter.ai/api/v1', "
            "60, NULL, 'active', ?, ?)",
            (stamp, stamp),
        )
        connection.execute(
            "INSERT INTO deployment_ai_provider_models ("
            "provider, model_id, display_name, supports_chat, supports_embedding, "
            "capability_status, enabled, created_at, updated_at"
            ") VALUES ('openrouter', 'openai/gpt-4o-mini', 'GPT', 1, 0, "
            "'verified', 1, ?, ?)",
            (stamp, stamp),
        )
        connection.execute(
            "INSERT INTO deployment_ai_provider_models ("
            "provider, model_id, display_name, supports_chat, supports_embedding, "
            "capability_status, enabled, created_at, updated_at"
            ") VALUES ('openrouter', 'openai/text-embedding-3-small', 'Embed', 0, 1, "
            "'verified', 0, ?, ?)",
            (stamp, stamp),
        )
        connection.execute(
            "INSERT INTO system_ai_defaults ("
            "id, chat_provider, chat_model, embedding_provider, embedding_model, "
            "created_at, updated_at"
            ") VALUES (1, 'openrouter', 'openai/gpt-4o-mini', 'openrouter', "
            "'openai/text-embedding-3-small', ?, ?)",
            (stamp, stamp),
        )
        connection.commit()
    finally:
        connection.close()


def test_023_backfills_unverified_preserves_identity_and_defaults(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.sqlite"
    migs_022 = tmp_path / "migs_022"
    _copy_migrations_through(migs_022, max_version=22)
    apply_migrations(path, migrations_dir=migs_022)
    assert _schema_version(path) == 22
    _seed_022_registry(path, _crypto())

    apply_migrations(path)
    assert _schema_version(path) >= 23
    assert _fk_violations(path) == []

    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        models = connection.execute(
            "SELECT * FROM deployment_ai_provider_models ORDER BY model_id"
        ).fetchall()
        assert len(models) == 2
        for row in models:
            assert int(row["supports_chat"]) == 0
            assert int(row["supports_embedding"]) == 0
            assert row["capability_status"] == "unverified"
            assert row["capability_source"] == "catalog:legacy"
            assert row["verified_at"] is None
            assert row["availability"] == "available"
        disabled = next(
            r for r in models if r["model_id"] == "openai/text-embedding-3-small"
        )
        assert int(disabled["enabled"]) == 0
        defaults = connection.execute(
            "SELECT * FROM system_ai_defaults WHERE id = 1"
        ).fetchone()
        assert defaults["chat_model"] == "openai/gpt-4o-mini"
        assert defaults["embedding_model"] == "openai/text-embedding-3-small"
        assert int(defaults["configuration_requires_attention"]) == 1
        # Provider CHECK removed — insert a registered-style id only via app,
        # but schema must not reject non-v1 literals at SQL level.
        info = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name = "
            "'deployment_ai_provider_connections'"
        ).fetchone()["sql"]
        assert "CHECK (provider IN" not in info
        assert "supports_chat INTEGER NOT NULL CHECK" in connection.execute(
            "SELECT sql FROM sqlite_master WHERE name = "
            "'deployment_ai_provider_models'"
        ).fetchone()["sql"]
        assert "DEFAULT 1" not in connection.execute(
            "SELECT sql FROM sqlite_master WHERE name = "
            "'deployment_ai_provider_models'"
        ).fetchone()["sql"].split("supports_chat", 1)[1].split(",", 1)[0]
    finally:
        connection.close()


def test_023_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    apply_migrations(path)
    first = _schema_version(path)
    apply_migrations(path)
    assert _schema_version(path) == first
    assert first >= 23
