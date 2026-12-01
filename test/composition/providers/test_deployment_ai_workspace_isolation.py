"""Shared deployment AI with workspace-scoped catalog isolation (#521)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from application.providers.resolve_deployment_ai import ResolveDeploymentAiPurpose
from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference, SourceType
from infrastructure.catalog.sql_catalog import SqlDocumentCatalog
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore
from infrastructure.providers.sql_system_ai import SqlSystemAiConfigurationStore


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x33" * 32, key_version=1)


def test_shared_ai_resolution_with_isolated_catalogs(tmp_path: Path) -> None:
    catalog_path = tmp_path / "catalog.sqlite"
    crypto = _crypto()
    creds = SqlDeploymentCredentialStore(catalog_path, crypto=crypto)
    created = creds.insert_active(
        credential_id="cred_or",
        provider="openrouter",
        plaintext_secret="shared-deployment-secret-xx",
        key_hint="t-xx",
        created_by="usr_admin",
    )
    SqlSystemAiConfigurationStore(catalog_path).upsert(
        primary_provider="openrouter",
        provider_base_url=None,
        credential_id=created.credential_id,
        default_chat_model="model-a",
        allowed_chat_models=["model-a"],
        embedding_model="embed-a",
        provider_timeout=60.0,
        ollama_base_url=None,
        ollama_default_model=None,
        ollama_timeout=None,
        ollama_probe_timeout=None,
    )

    resolve = ResolveDeploymentAiPurpose(
        config_store=SqlSystemAiConfigurationStore(catalog_path),
        credential_store=creds,
        ensure_promotion_ready=lambda: None,
    )
    assert resolve.execute("chat").model_id == resolve.execute("chat").model_id
    chat_a = resolve.execute("chat")
    chat_b = resolve.execute("chat")
    assert chat_a.credential_id == chat_b.credential_id == created.credential_id

    now = datetime(2026, 1, 1, tzinfo=UTC)
    cat_a = SqlDocumentCatalog(catalog_path, "ws-a")
    cat_b = SqlDocumentCatalog(catalog_path, "ws-b")
    cat_a.upsert(
        CatalogDocument(
            reference=SourceReference(
                source_type=SourceType.KNOWLEDGE_DOCUMENT, source_id="only-a"
            ),
            file_name="a.md",
            title="a",
            content_format="markdown",
            status=CatalogStatus.READY,
            created_at=now,
            updated_at=now,
            chunk_count=1,
            error=None,
            processing_fingerprint="fp-a",
        )
    )
    cat_b.upsert(
        CatalogDocument(
            reference=SourceReference(
                source_type=SourceType.KNOWLEDGE_DOCUMENT, source_id="only-b"
            ),
            file_name="b.md",
            title="b",
            content_format="markdown",
            status=CatalogStatus.READY,
            created_at=now,
            updated_at=now,
            chunk_count=1,
            error=None,
            processing_fingerprint="fp-b",
        )
    )

    assert [d.reference.source_id for d in cat_a.all()] == ["only-a"]
    assert [d.reference.source_id for d in cat_b.all()] == ["only-b"]
    assert cat_a.get(
        SourceReference(source_type=SourceType.KNOWLEDGE_DOCUMENT, source_id="only-b")
    ) is None
    assert cat_b.get(
        SourceReference(source_type=SourceType.KNOWLEDGE_DOCUMENT, source_id="only-a")
    ) is None
