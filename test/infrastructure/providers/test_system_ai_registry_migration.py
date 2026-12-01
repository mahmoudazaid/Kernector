"""Forward migration #527 registry from #520 configuration."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.providers._vault import encrypt_deployment_secret, now_iso
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository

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


def _vault_fingerprint(path: Path) -> list[tuple]:
    connection = sqlite3.connect(path)
    try:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT id, provider, encrypted_secret, nonce, encryption_key_version, "
            "key_hint, status FROM deployment_ai_credentials ORDER BY id"
        ).fetchall()
        return [
            (
                row["id"],
                row["provider"],
                bytes(row["encrypted_secret"]),
                bytes(row["nonce"]),
                int(row["encryption_key_version"]),
                row["key_hint"],
                row["status"],
            )
            for row in rows
        ]
    finally:
        connection.close()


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


def _seed_openrouter_520(path: Path, crypto: SecretCrypto) -> None:
    credential_id = "cred_or_1"
    envelope = encrypt_deployment_secret(
        crypto,
        "sk-openrouter-secret",
        credential_id=credential_id,
        provider="openrouter",
    )
    stamp = now_iso()
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "INSERT INTO deployment_ai_credentials ("
            "id, provider, encrypted_secret, nonce, encryption_key_version, "
            "key_hint, status, created_by, created_at, updated_at, rotated_at"
            ") VALUES (?, 'openrouter', ?, ?, ?, 'cret', 'active', 'usr_admin', ?, ?, NULL)",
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
            "INSERT INTO system_ai_configuration ("
            "id, primary_provider, provider_base_url, credential_id, "
            "default_chat_model, allowed_chat_models_json, embedding_model, "
            "provider_timeout, ollama_base_url, ollama_default_model, "
            "ollama_timeout, ollama_probe_timeout, created_at, updated_at"
            ") VALUES (1, 'openrouter', 'https://openrouter.ai/api/v1', ?, "
            "'openai/gpt-4o-mini', ?, 'openai/text-embedding-3-small', 60, "
            "NULL, NULL, NULL, NULL, ?, ?)",
            (
                credential_id,
                json.dumps(["openai/gpt-4o-mini", "anthropic/claude-sonnet-4.5"]),
                stamp,
                stamp,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def test_empty_catalog_invents_no_registry_rows(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    apply_migrations(path)
    connection = sqlite3.connect(path)
    try:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM deployment_ai_provider_connections"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM deployment_ai_provider_models"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM system_ai_defaults").fetchone()[0]
            == 0
        )
    finally:
        connection.close()
    assert _fk_violations(path) == []
    assert _schema_version(path) >= 23


def test_apply_migrations_twice_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    apply_migrations(path)
    first = _schema_version(path)
    apply_migrations(path)
    assert _schema_version(path) == first


def test_seed_from_system_ai_configuration_openrouter_ownership(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.sqlite"
    migrations_to_020 = tmp_path / "migs_020"
    _copy_migrations_through(migrations_to_020, max_version=20)
    apply_migrations(path, migrations_dir=migrations_to_020)

    crypto = _crypto()
    _seed_openrouter_520(path, crypto)
    before_vault = _vault_fingerprint(path)

    apply_migrations(path)
    assert _vault_fingerprint(path) == before_vault
    assert _fk_violations(path) == []

    repo = SqlSystemAiProvidersRepository(path, crypto=crypto)
    cards = {c.provider: c for c in repo.list_provider_cards()}
    assert set(cards) == {"openrouter"}
    assert cards["openrouter"].status == "active"
    models = {m.model_id: m for m in repo.list_models("openrouter")}
    assert "openai/gpt-4o-mini" in models
    assert models["openai/gpt-4o-mini"].via_label == "via OpenRouter"
    # #533 migration distrusts legacy inferred capability columns.
    assert models["openai/gpt-4o-mini"].supports_chat is False
    assert models["openai/gpt-4o-mini"].capability_status == "unverified"
    assert "openai/text-embedding-3-small" in models
    assert models["openai/text-embedding-3-small"].supports_embedding is False
    assert models["openai/text-embedding-3-small"].capability_status == "unverified"
    defaults = repo.get_defaults()
    assert defaults.chat_provider == "openrouter"
    assert defaults.chat_model == "openai/gpt-4o-mini"
    assert defaults.embedding_provider == "openrouter"
    assert defaults.embedding_model == "openai/text-embedding-3-small"
    assert defaults.configuration_requires_attention is True


def test_invalid_allowed_chat_models_json_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    migrations_to_020 = tmp_path / "migs_020"
    _copy_migrations_through(migrations_to_020, max_version=20)
    apply_migrations(path, migrations_dir=migrations_to_020)
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "INSERT INTO system_ai_configuration ("
            "id, primary_provider, provider_base_url, credential_id, "
            "default_chat_model, allowed_chat_models_json, embedding_model, "
            "provider_timeout, ollama_base_url, ollama_default_model, "
            "ollama_timeout, ollama_probe_timeout, created_at, updated_at"
            ") VALUES (1, 'openrouter', NULL, NULL, 'openai/gpt-4o-mini', "
            "'not-json', 'openai/text-embedding-3-small', 60, NULL, NULL, NULL, NULL, "
            "'2020-01-01T00:00:00+00:00', '2020-01-01T00:00:00+00:00')"
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(Exception):
        apply_migrations(path)
    # 021 capability_status applies; 022 registry fails closed.
    assert _schema_version(path) == 21


def test_migration_failure_rolls_back_then_retry_succeeds(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    only020 = tmp_path / "only020"
    _copy_migrations_through(only020, max_version=20)
    apply_migrations(path, migrations_dir=only020)
    assert _schema_version(path) == 20

    broken_dir = tmp_path / "broken"
    _copy_migrations_through(broken_dir, max_version=20)
    (broken_dir / "021_broken.sql").write_text(
        "SELECT RAISE(ABORT, 'forced failure');\n",
        encoding="utf-8",
    )
    with pytest.raises(Exception):
        apply_migrations(path, migrations_dir=broken_dir)
    assert _schema_version(path) == 20

    apply_migrations(path)
    assert _schema_version(path) >= 23


def test_ollama_primary_leaves_embedding_default_unset(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    migrations_to_020 = tmp_path / "migs_020"
    _copy_migrations_through(migrations_to_020, max_version=20)
    apply_migrations(path, migrations_dir=migrations_to_020)
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "INSERT INTO system_ai_configuration ("
            "id, primary_provider, provider_base_url, credential_id, "
            "default_chat_model, allowed_chat_models_json, embedding_model, "
            "provider_timeout, ollama_base_url, ollama_default_model, "
            "ollama_timeout, ollama_probe_timeout, created_at, updated_at"
            ") VALUES (1, 'ollama', NULL, NULL, 'llama3', ?, "
            "'openai/text-embedding-3-small', 30, 'http://localhost:11434', 'llama3', "
            "30, 5, '2020-01-01T00:00:00+00:00', '2020-01-01T00:00:00+00:00')",
            (json.dumps(["llama3"]),),
        )
        connection.commit()
    finally:
        connection.close()
    apply_migrations(path)
    repo = SqlSystemAiProvidersRepository(path, crypto=_crypto())
    defaults = repo.get_defaults()
    assert defaults.chat_provider == "ollama"
    assert defaults.chat_model == "llama3"
    assert defaults.embedding_provider is None
    assert defaults.embedding_model is None
    assert {c.provider for c in repo.list_provider_cards()} == {"ollama"}
