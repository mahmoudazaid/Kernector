"""Suite-wide isolation from a developer ``.env`` catalog configuration."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest


_SUITE_VAULT_KEY_BYTES = b"\x11" * 32
_SUITE_VAULT_KEY_B64 = base64.b64encode(_SUITE_VAULT_KEY_BYTES).decode()
_SUITE_CHAT_MODEL = "openai/gpt-4o-mini"
_SUITE_EMBEDDING_MODEL = "qwen/qwen3-embedding-8b"


def _seed_suite_system_ai(catalog_path: Path) -> None:
    """Seed deployment System AI so composition sync/upload resolve without env."""
    from domain.providers.model_capabilities import ModelCapability
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_system_ai_providers import (
        SqlSystemAiProvidersRepository,
    )
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    crypto = SecretCrypto(master_key=_SUITE_VAULT_KEY_BYTES, key_version=1)
    repo = SqlSystemAiProvidersRepository(catalog_path, crypto=crypto)
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="sk-suite-openrouter-test-key",
        actor_user_id="usr_suite",
    )
    seed_catalog_models(
        repo,
        "openrouter",
        [
            (_SUITE_CHAT_MODEL, frozenset({ModelCapability.CHAT})),
            (_SUITE_EMBEDDING_MODEL, frozenset({ModelCapability.EMBEDDING})),
        ],
        enabled=True,
    )
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model=_SUITE_CHAT_MODEL,
        embedding_provider="openrouter",
        embedding_model=_SUITE_EMBEDDING_MODEL,
    )


@pytest.fixture(autouse=True)
def _isolate_settings_from_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop ``load_settings`` from copying a developer ``.env`` into ``os.environ``.

    ``load_settings`` calls ``load_dotenv(override=False)``. Catalog paths are
    also pinned under ``tmp_path`` so tests never touch ``data/catalog``.
    Seeds System AI Providers + Defaults (#531) so runtime never needs env fallback.
    """
    monkeypatch.setattr("infrastructure.config.load_dotenv", lambda *a, **k: False)
    catalog_path = tmp_path / "catalog.sqlite"
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(catalog_path))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv("DOCUMENT_UPLOAD_BLOB_PATH", str(tmp_path / "upload-blobs"))
    monkeypatch.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY", _SUITE_VAULT_KEY_B64)
    monkeypatch.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", "1")
    # Stale leftover until S3 ignores these; runtime no longer consults them (#531).
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", "1")
    monkeypatch.setenv(
        "WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", "test-workspace"
    )
    monkeypatch.delenv("DOCUMENT_CATALOG_BACKEND", raising=False)
    monkeypatch.delenv("DOCUMENT_CATALOG_PATH", raising=False)
    monkeypatch.delenv("JIRA_DC_BASE_URL", raising=False)
    monkeypatch.delenv("JIRA_DC_TOKEN", raising=False)
    monkeypatch.delenv("XRAY_DEPLOYMENT", raising=False)
    _seed_suite_system_ai(catalog_path)
