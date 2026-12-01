"""Shared deployment AI with workspace-scoped catalog isolation (#521)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from application.providers.resolve_deployment_ai import ResolveDeploymentAiPurpose
from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference, SourceType
from domain.providers.model_capabilities import ModelCapability
from infrastructure.catalog.sql_catalog import SqlDocumentCatalog
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository
from test.infrastructure.providers.system_ai_providers_contract import _verify_models


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x33" * 32, key_version=1)


def test_shared_ai_resolution_with_isolated_catalogs(tmp_path: Path) -> None:
    catalog_path = tmp_path / "catalog.sqlite"
    crypto = _crypto()
    creds = SqlDeploymentCredentialStore(catalog_path, crypto=crypto)
    # Seed registry via providers repo (creates credential + models + defaults).
    providers = SqlSystemAiProvidersRepository(catalog_path, crypto=crypto)
    providers.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        api_key="shared-deployment-secret-xx",
        actor_user_id="usr_admin",
    )
    providers.add_model(
        "openrouter", model_id="openai/gpt-4o-mini", display_name=None
    )
    providers.add_model(
        "openrouter",
        model_id="openai/text-embedding-3-small",
        display_name=None,
    )
    _verify_models(
        providers,
        "openrouter",
        [
            ("openai/gpt-4o-mini", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
    )
    providers.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/gpt-4o-mini",
        embedding_provider="openrouter",
        embedding_model="openai/text-embedding-3-small",
    )
    active = creds.get_active("openrouter")
    assert active is not None

    resolve = ResolveDeploymentAiPurpose(
        providers=providers,
        credential_store=creds,
        ensure_promotion_ready=lambda: None,
    )
    assert resolve.execute("chat").model_id == resolve.execute("chat").model_id
    chat_a = resolve.execute("chat")
    chat_b = resolve.execute("chat")
    assert chat_a.credential_id == chat_b.credential_id == active.credential_id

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
