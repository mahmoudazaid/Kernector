"""Lexical hydrate reads every stored chunk, including large collections."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from domain.knowledge import (
    DocumentChunk,
    EmbeddedChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from infrastructure.config import ChromaSettings
from infrastructure.lexical.bm25 import Bm25LexicalIndex
from infrastructure.vectorstore.chroma import ChromaVectorStore
from infrastructure.vectorstore.workspace_path import workspace_chroma_persist_path

COLLECTION = "kernector_knowledge"
ALIGNED = (1.0, 0.0, 0.0)


def _store(path: Path, collection: str = COLLECTION) -> ChromaVectorStore:
    return ChromaVectorStore(
        ChromaSettings(persist_path=path, collection=collection)
    )


def _embedded(
    source_id: str,
    content: str,
    *,
    index: int = 0,
    title: str | None = None,
) -> EmbeddedChunk:
    metadata = SourceMetadata(
        SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
        title=title or source_id,
    )
    return EmbeddedChunk(
        chunk=DocumentChunk(metadata=metadata, index=index, content=content),
        vector=list(ALIGNED),
    )


def _sqlite_variable_limit() -> int:
    connection = sqlite3.connect(":memory:")
    try:
        return int(connection.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER))
    finally:
        connection.close()


def test_list_embedded_chunks_returns_every_record_above_sqlite_variable_limit(
    tmp_path: Path,
) -> None:
    """A collection larger than SQLite's parameter limit must hydrate fully."""
    store = _store(tmp_path / "chroma")
    expected = _sqlite_variable_limit() + 1
    batch_size = 500
    for start in range(0, expected, batch_size):
        store.upsert(
            [
                _embedded(f"doc-{index}", f"body {index} token-{index}")
                for index in range(start, min(start + batch_size, expected))
            ]
        )

    listed = store.list_embedded_chunks()
    source_ids = [item.chunk.source_id for item in listed]

    assert store.count() == expected
    assert len(listed) == expected
    assert len(set(source_ids)) == expected
    assert set(source_ids) == {f"doc-{index}" for index in range(expected)}
    first = next(item for item in listed if item.chunk.source_id == "doc-0")
    assert tuple(first.vector) == ALIGNED
    assert first.chunk.content == "body 0 token-0"
    assert first.chunk.metadata.title == "doc-0"


def test_list_embedded_chunks_returns_empty_sequence_for_empty_collection(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path / "chroma")
    assert store.count() == 0
    assert store.list_embedded_chunks() == ()


def test_list_embedded_chunks_returns_small_collection_records(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path / "chroma")
    store.upsert(
        [
            _embedded("alpha", "alpha body", title="Alpha"),
            _embedded("beta", "beta body", title="Beta"),
        ]
    )

    listed = store.list_embedded_chunks()
    by_id = {item.chunk.source_id: item for item in listed}

    assert len(listed) == 2
    assert set(by_id) == {"alpha", "beta"}
    assert by_id["alpha"].chunk.content == "alpha body"
    assert by_id["alpha"].chunk.metadata.title == "Alpha"
    assert tuple(by_id["beta"].vector) == ALIGNED


def test_list_embedded_chunks_returns_every_record_across_multiple_pages(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path / "chroma")
    expected = 501
    store.upsert(
        [_embedded(f"page-{index}", f"page body {index}") for index in range(expected)]
    )

    listed = store.list_embedded_chunks()
    source_ids = [item.chunk.source_id for item in listed]

    assert store.count() == expected
    assert len(listed) == expected
    assert len(set(source_ids)) == expected
    assert set(source_ids) == {f"page-{index}" for index in range(expected)}


def test_list_embedded_chunks_preserves_workspace_isolation(tmp_path: Path) -> None:
    root = tmp_path / "chroma"
    alpha = _store(workspace_chroma_persist_path(root, "alpha-ws"))
    beta = _store(workspace_chroma_persist_path(root, "beta-ws"))
    alpha.upsert(
        [_embedded(f"alpha-{index}", f"alpha body {index}") for index in range(501)]
    )
    beta.upsert(
        [_embedded(f"beta-{index}", f"beta body {index}") for index in range(3)]
    )

    alpha_ids = {item.chunk.source_id for item in alpha.list_embedded_chunks()}
    beta_ids = {item.chunk.source_id for item in beta.list_embedded_chunks()}

    assert alpha.count() == 501
    assert beta.count() == 3
    assert alpha_ids == {f"alpha-{index}" for index in range(501)}
    assert beta_ids == {f"beta-{index}" for index in range(3)}
    assert alpha_ids.isdisjoint(beta_ids)


def test_hybrid_lexical_hydration_indexes_paged_embedded_chunks(
    tmp_path: Path,
) -> None:
    persist = tmp_path / "chroma"
    writer = _store(persist)
    writer.upsert(
        [
            _embedded(f"doc-{index}", f"document {index} filler")
            for index in range(500)
        ]
        + [_embedded("needle", "unique ERR-4021 lexical token")]
    )

    reader = _store(persist)
    lexical = Bm25LexicalIndex()
    lexical.upsert(reader.list_embedded_chunks())
    hits = lexical.search("ERR-4021", 5)

    assert reader.count() == 501
    assert len(hits) >= 1
    assert hits[0].chunk.source_id == "needle"
