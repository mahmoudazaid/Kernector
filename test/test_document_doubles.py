"""Behavior of shared document-management test doubles."""

from __future__ import annotations

from datetime import UTC, datetime

from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference, SourceType
from test.document_doubles import InMemoryDocumentCatalog


def _document(
    *,
    source_id: str,
    content_fingerprint: str | None = None,
    provider_content_hash: str | None = None,
) -> CatalogDocument:
    stamp = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)
    return CatalogDocument(
        reference=SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
        file_name="guide.md",
        title="Guide",
        content_format="markdown",
        status=CatalogStatus.READY,
        created_at=stamp,
        updated_at=stamp,
        chunk_count=1,
        error=None,
        content_fingerprint=content_fingerprint,
        provider_content_hash=provider_content_hash,
    )


def test_in_memory_find_by_fingerprint_matches_each_key_separately() -> None:
    catalog = InMemoryDocumentCatalog()
    by_text = _document(source_id="text-id", content_fingerprint="text-fp")
    by_hash = _document(source_id="hash-id", provider_content_hash="raw-hash")
    catalog.upsert(by_text)
    catalog.upsert(by_hash)

    assert catalog.find_by_fingerprint(content_fingerprint="text-fp") == (by_text,)
    assert catalog.find_by_fingerprint(provider_content_hash="raw-hash") == (by_hash,)
    assert catalog.find_by_fingerprint() == ()
    assert (
        catalog.find_by_fingerprint(
            content_fingerprint="text-fp",
            provider_content_hash="raw-hash",
        )
        == ()
    )
