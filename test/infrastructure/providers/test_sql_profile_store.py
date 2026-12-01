"""SqlProfileStore persistence contract (#463)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from domain.providers.errors import ProfileNotFoundError
from domain.providers.profiles import ProfileStatus, WorkspaceAiProfile
from infrastructure.catalog import _connection
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_profiles import ProfileStoreError, SqlProfileStore
from infrastructure.providers.sql_store import SqlCredentialStore


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x11" * 32, key_version=1)


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    return tmp_path / "catalog.sqlite"


@pytest.fixture
def store(catalog_path: Path) -> SqlProfileStore:
    return SqlProfileStore(catalog_path, "ws-a")


def _ensure_credential(
    catalog_path: Path,
    *,
    workspace_id: str = "ws-a",
    credential_id: str = "cred_1",
    provider: str = "openrouter",
) -> None:
    SqlCredentialStore(catalog_path, workspace_id, crypto=_crypto()).insert_active(
        credential_id=credential_id,
        provider=provider,
        plaintext_secret="test-super-secret-value",
        key_hint="alue",
        created_by="usr_admin",
    )


def _upsert(
    store: SqlProfileStore,
    *,
    profile_id: str = "prof_1",
    purpose: str = "chat",
    provider: str = "openrouter",
    model_id: str = "openrouter/auto",
    base_url: str | None = "https://openrouter.ai/api/v1",
    credential_id: str | None = "cred_1",
    parameters: dict[str, object] | None = None,
    status: ProfileStatus = ProfileStatus.ACTIVE,
) -> WorkspaceAiProfile:
    return store.upsert(
        profile_id=profile_id,
        purpose=purpose,  # type: ignore[arg-type]
        provider=provider,
        model_id=model_id,
        base_url=base_url,
        credential_id=credential_id,
        parameters=parameters or {"temperature": 0.2},
        status=status,
    )


def test_upsert_and_get_by_purpose_return_non_secret_fields(
    catalog_path: Path, store: SqlProfileStore
) -> None:
    _ensure_credential(catalog_path)
    created = _upsert(store)
    loaded = store.get("chat")
    assert loaded is not None
    assert loaded.profile_id == "prof_1"
    assert loaded.workspace_id == "ws-a"
    assert loaded.purpose == "chat"
    assert loaded.provider == "openrouter"
    assert loaded.model_id == "openrouter/auto"
    assert loaded.base_url == "https://openrouter.ai/api/v1"
    assert loaded.credential_id == "cred_1"
    assert loaded.parameters == {"temperature": 0.2}
    assert loaded.status is ProfileStatus.ACTIVE
    assert created == loaded


def test_upsert_preserves_profile_id_and_created_at(
    catalog_path: Path, store: SqlProfileStore
) -> None:
    _ensure_credential(catalog_path)
    first = _upsert(store, profile_id="prof_1", model_id="old-model")
    updated = _upsert(
        store,
        profile_id="prof_should_be_ignored",
        model_id="new-model",
        parameters={"max_tokens": 50},
    )
    assert updated.profile_id == "prof_1"
    assert updated.created_at == first.created_at
    assert updated.model_id == "new-model"
    assert updated.parameters == {"max_tokens": 50}
    assert updated.updated_at >= first.updated_at
    assert len(store.list()) == 1


def test_ollama_profile_allows_null_credential(store: SqlProfileStore) -> None:
    created = _upsert(
        store,
        provider="ollama",
        model_id="llama3",
        base_url="http://127.0.0.1:11434",
        credential_id=None,
        parameters={},
    )
    assert created.credential_id is None
    assert store.get("chat") is not None
    assert store.get("chat").credential_id is None


def test_get_by_id_and_list(catalog_path: Path, store: SqlProfileStore) -> None:
    _ensure_credential(catalog_path, credential_id="cred_1", provider="openrouter")
    _ensure_credential(
        catalog_path, credential_id="cred_embed", provider="openai"
    )
    _upsert(store, profile_id="prof_chat", purpose="chat")
    _upsert(
        store,
        profile_id="prof_embed",
        purpose="embedding",
        provider="openai",
        model_id="text-embedding-3-small",
        base_url=None,
        credential_id="cred_embed",
        parameters={},
    )
    assert store.get_by_id("prof_embed") is not None
    assert store.get_by_id("prof_embed").purpose == "embedding"
    assert {p.purpose for p in store.list()} == {"chat", "embedding"}


def test_disable_marks_profile_disabled(
    catalog_path: Path, store: SqlProfileStore
) -> None:
    _ensure_credential(catalog_path)
    _upsert(store)
    disabled = store.disable("chat")
    assert disabled.status is ProfileStatus.DISABLED
    assert store.get("chat") is not None
    assert store.get("chat").status is ProfileStatus.DISABLED


def test_disable_missing_raises_not_found(store: SqlProfileStore) -> None:
    with pytest.raises(ProfileNotFoundError):
        store.disable("judge")


def test_workspace_isolation(catalog_path: Path) -> None:
    _ensure_credential(catalog_path, workspace_id="ws-a", credential_id="cred_a")
    _ensure_credential(
        catalog_path,
        workspace_id="ws-b",
        credential_id="cred_b",
        provider="openai",
    )
    store_a = SqlProfileStore(catalog_path, "ws-a")
    store_b = SqlProfileStore(catalog_path, "ws-b")
    _upsert(store_a, profile_id="prof_a", credential_id="cred_a")
    _upsert(
        store_b,
        profile_id="prof_b",
        provider="openai",
        model_id="gpt-4o",
        credential_id="cred_b",
        base_url=None,
        parameters={},
    )
    assert store_a.get("chat") is not None
    assert store_a.get("chat").credential_id == "cred_a"
    assert store_a.get_by_id("prof_b") is None
    assert store_b.get("chat") is not None
    assert store_b.get("chat").credential_id == "cred_b"
    assert store_b.get_by_id("prof_a") is None


def test_upsert_rejects_workspace_mismatch(
    catalog_path: Path, store: SqlProfileStore
) -> None:
    _ensure_credential(catalog_path)
    with pytest.raises(ProfileStoreError, match="workspace_id"):
        store.upsert(
            profile_id="prof_1",
            purpose="chat",
            provider="openrouter",
            model_id="m",
            base_url=None,
            credential_id="cred_1",
            parameters={},
            status=ProfileStatus.ACTIVE,
            workspace_id="ws-other",
        )


def test_foreign_key_rejects_unknown_credential(
    catalog_path: Path, store: SqlProfileStore
) -> None:
    with pytest.raises(ProfileStoreError):
        _upsert(store, credential_id="cred_missing")


def test_foreign_keys_enabled_on_catalog_connection(catalog_path: Path) -> None:
    SqlProfileStore(catalog_path, "ws-a")
    connection = _connection.connect(catalog_path)
    try:
        enabled = connection.execute("PRAGMA foreign_keys").fetchone()[0]
    finally:
        connection.close()
    assert enabled == 1


def test_schema_checks_and_unique_purpose(
    catalog_path: Path, store: SqlProfileStore
) -> None:
    _ensure_credential(catalog_path)
    _upsert(store)
    connection = _connection.connect(catalog_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO workspace_ai_profiles ("
                "id, workspace_id, purpose, provider, model_id, base_url, "
                "credential_id, parameters_json, status, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "prof_dup",
                    "ws-a",
                    "chat",
                    "openrouter",
                    "m",
                    None,
                    "cred_1",
                    "{}",
                    "active",
                    "t",
                    "t",
                ),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO workspace_ai_profiles ("
                "id, workspace_id, purpose, provider, model_id, base_url, "
                "credential_id, parameters_json, status, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "prof_bad",
                    "ws-a",
                    "summarize",
                    "openrouter",
                    "m",
                    None,
                    "cred_1",
                    "{}",
                    "active",
                    "t",
                    "t",
                ),
            )
    finally:
        connection.close()


def test_malformed_parameters_json_fails_closed(
    catalog_path: Path, store: SqlProfileStore
) -> None:
    _ensure_credential(catalog_path)
    _upsert(store)
    connection = _connection.connect(catalog_path)
    try:
        connection.execute("BEGIN")
        connection.execute(
            "UPDATE workspace_ai_profiles SET parameters_json = ? "
            "WHERE workspace_id = ? AND purpose = ?",
            ("not-json", "ws-a", "chat"),
        )
        connection.execute("COMMIT")
    finally:
        connection.close()
    with pytest.raises(ProfileStoreError, match="malformed"):
        store.get("chat")


def test_table_has_no_secret_columns(
    catalog_path: Path, store: SqlProfileStore
) -> None:
    _ensure_credential(catalog_path)
    _upsert(store)
    connection = sqlite3.connect(catalog_path)
    try:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(workspace_ai_profiles)")
        }
    finally:
        connection.close()
    assert "encrypted_secret" not in columns
    assert "nonce" not in columns
    assert "plaintext_secret" not in columns
    assert "parameters_json" in columns


def test_sql_profiles_module_has_no_vault_imports() -> None:
    import infrastructure.providers.sql_profiles as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "SecretCrypto" not in source
    assert "CredentialVaultStoreError" not in source
    assert "_vault" not in source
