"""Fail-closed retrieval guard when READY docs mismatch processing fingerprint (#464)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from application.chunking import CHUNKER_VERSION
from application.providers.reindex_guard import (
    ReindexRequired,
    require_ready_processing_fingerprint,
)
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ProcessingProfile,
    SourceReference,
    SourceType,
)


@dataclass
class FakeCatalog:
    docs: list[CatalogDocument] = field(default_factory=list)

    def all(self) -> list[CatalogDocument]:
        return list(self.docs)

    def get(self, reference: SourceReference) -> CatalogDocument | None:
        for doc in self.docs:
            if doc.reference == reference:
                return doc
        return None

    def upsert(self, document: CatalogDocument) -> None:
        self.docs.append(document)

    def delete(self, reference: SourceReference) -> None:
        self.docs = [d for d in self.docs if d.reference != reference]

    def count(self, *, source_type=None, status=None) -> int:
        return len(self.docs)


def _doc(
    *,
    status: CatalogStatus = CatalogStatus.READY,
    processing_fingerprint: str | None,
) -> CatalogDocument:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return CatalogDocument(
        reference=SourceReference(
            source_type=SourceType.KNOWLEDGE_DOCUMENT, source_id="doc-1"
        ),
        file_name="a.md",
        title="a",
        content_format="markdown",
        status=status,
        created_at=now,
        updated_at=now,
        chunk_count=1,
        error=None,
        processing_fingerprint=processing_fingerprint,
    )


def _profile(embedding_model: str = "id-a") -> ProcessingProfile:
    return ProcessingProfile(
        chunker_version=CHUNKER_VERSION,
        chunk_size=800,
        chunk_overlap=100,
        embedding_model=embedding_model,
    )


def test_matching_ready_docs_pass() -> None:
    profile = _profile()
    catalog = FakeCatalog(
        docs=[_doc(processing_fingerprint=profile.fingerprint)]
    )
    require_ready_processing_fingerprint(catalog, profile)


def test_equivalent_openrouter_base_url_forms_pass() -> None:
    unset = _profile(
        '{"base_url":null,"model_id":"qwen/qwen3-embedding-8b",'
        '"parameters":{},"provider":"openrouter"}'
    )
    default = _profile(
        '{"base_url":"https://openrouter.ai/api/v1",'
        '"model_id":"qwen/qwen3-embedding-8b",'
        '"parameters":{},"provider":"openrouter"}'
    )
    catalog = FakeCatalog(docs=[_doc(processing_fingerprint=unset.fingerprint)])
    require_ready_processing_fingerprint(catalog, default)


def test_mismatch_ready_doc_raises_reindex_required() -> None:
    profile = _profile("id-a")
    other = _profile("id-b")
    catalog = FakeCatalog(docs=[_doc(processing_fingerprint=other.fingerprint)])
    with pytest.raises(ReindexRequired):
        require_ready_processing_fingerprint(catalog, profile)


def test_null_ready_fingerprint_raises_reindex_required() -> None:
    profile = _profile()
    catalog = FakeCatalog(docs=[_doc(processing_fingerprint=None)])
    with pytest.raises(ReindexRequired):
        require_ready_processing_fingerprint(catalog, profile)


def test_non_ready_mismatch_ignored() -> None:
    profile = _profile("id-a")
    other = _profile("id-b")
    catalog = FakeCatalog(
        docs=[
            _doc(
                status=CatalogStatus.PENDING,
                processing_fingerprint=other.fingerprint,
            )
        ]
    )
    require_ready_processing_fingerprint(catalog, profile)
