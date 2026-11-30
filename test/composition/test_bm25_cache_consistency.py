"""BM25 process-cache consistency after replace/delete/reindex (#448)."""

from __future__ import annotations

from pathlib import Path

import pytest

from composition.container import (
    build_vector_store,
    load_settings,
    reindex_filter_metadata,
)
from domain.knowledge import (
    DocumentChunk,
    EmbeddedChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from infrastructure.vectorstore.dual_write import DualWriteVectorStore
from presentation.http.deps import (
    get_settings,
    get_vector_store_for,
    invalidate_vector_store_cache,
)


@pytest.fixture
def hybrid_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("CHROMA_COLLECTION", "kernector_knowledge")
    monkeypatch.setenv("HYBRID_SEARCH_ENABLED", "true")
    monkeypatch.setenv("HYBRID_ALPHA", "0.5")
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_a")
    monkeypatch.setenv(
        "DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite")
    )
    get_settings.cache_clear()
    invalidate_vector_store_cache()
    yield
    invalidate_vector_store_cache()
    get_settings.cache_clear()


def _embed(content: str, source_id: str = "doc") -> EmbeddedChunk:
    return EmbeddedChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(
                SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
                extra={"topic": "alpha"},
            ),
            index=0,
            content=content,
        ),
        vector=[1.0, 0.0, 0.0],
    )


def test_cached_store_same_instance_per_workspace(hybrid_env) -> None:
    first = get_vector_store_for("ws_a")
    second = get_vector_store_for("ws_a")
    other = get_vector_store_for("ws_b")
    assert first is second
    assert first is not other


def test_replace_and_delete_update_cached_bm25(hybrid_env) -> None:
    store = get_vector_store_for("ws_a")
    assert isinstance(store, DualWriteVectorStore)
    store.upsert([_embed("first-token-body")])
    assert store.lexical.search("first-token-body", 1)[0].chunk.content == (
        "first-token-body"
    )

    store.upsert([_embed("second-token-body")])
    assert store.lexical.search("second-token-body", 1)[0].chunk.content == (
        "second-token-body"
    )
    assert all(
        "first-token-body" not in hit.chunk.content
        for hit in store.lexical.search("first-token-body", 5)
    )

    store.delete_source(SourceReference("doc", SourceType.KNOWLEDGE_DOCUMENT))
    assert store.lexical.search("second-token-body", 5) == ()


def test_reindex_invalidates_cached_dual_write_bm25(hybrid_env) -> None:
    settings = load_settings()
    store = get_vector_store_for("ws_a")
    store.upsert([_embed("filterable-body")])
    assert isinstance(store, DualWriteVectorStore)

    rewritten = reindex_filter_metadata(settings, workspace_id="ws_a")
    assert rewritten >= 1
    # Chroma-only reindex leaves DualWrite BM25 stale until cache drop.
    invalidate_vector_store_cache("ws_a")
    rebuilt = get_vector_store_for("ws_a")
    assert rebuilt is not store
    assert isinstance(rebuilt, DualWriteVectorStore)
    assert rebuilt.lexical.search("filterable-body", 1)[0].chunk.content == (
        "filterable-body"
    )
