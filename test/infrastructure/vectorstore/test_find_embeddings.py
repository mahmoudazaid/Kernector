"""VectorStore.find_embeddings: reuse lookup across Chroma, dual-write, and doubles."""

from pathlib import Path

import pytest

from domain.knowledge import (
    DocumentChunk,
    EmbeddedChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
    chunk_content_sha256,
)
from infrastructure.vectorstore.chroma import ChromaVectorStore, _derive_id
from infrastructure.vectorstore.dual_write import DualWriteVectorStore
from test.doubles import InMemoryLexicalIndex, InMemoryVectorStore
from test.infrastructure.vectorstore.test_chroma import (
    ALIGNED,
    ORTHOGONAL,
    PROFILE,
    make_chunk,
    make_embedded,
    settings,
)


@pytest.fixture
def store(tmp_path: Path) -> ChromaVectorStore:
    return ChromaVectorStore(settings(tmp_path / "chroma"))


def _hash(content: str) -> str:
    return chunk_content_sha256(content)


def test_find_embeddings_empty_input_returns_empty_without_query(
    store: ChromaVectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[object] = []

    def boom(*_args: object, **_kwargs: object) -> object:
        calls.append(True)
        raise AssertionError("collection.get must not be called")

    monkeypatch.setattr(store._collection, "get", boom)
    assert store.find_embeddings([], PROFILE) == {}
    assert calls == []


def test_find_embeddings_returns_hit_for_matching_hash_and_profile(
    store: ChromaVectorStore,
) -> None:
    content = "cached-body"
    store.upsert([make_embedded(content=content, embedding_profile=PROFILE)])
    found = store.find_embeddings([_hash(content)], PROFILE)
    assert list(found) == [_hash(content)]
    assert tuple(found[_hash(content)]) == ALIGNED


def test_find_embeddings_misses_when_profile_differs(store: ChromaVectorStore) -> None:
    content = "cached-body"
    store.upsert([make_embedded(content=content, embedding_profile=PROFILE)])
    assert store.find_embeddings([_hash(content)], "other-profile") == {}


def test_find_embeddings_batches_large_hash_lists(
    store: ChromaVectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "infrastructure.vectorstore.chroma._FIND_EMBEDDINGS_BATCH_SIZE", 2
    )
    contents = [f"body-{index}" for index in range(5)]
    store.upsert(
        [
            make_embedded(
                source_id=f"doc-{index}",
                content=content,
                embedding_profile=PROFILE,
            )
            for index, content in enumerate(contents)
        ]
    )
    hashes = [_hash(content) for content in contents]
    found = store.find_embeddings(hashes, PROFILE)
    assert set(found) == set(hashes)


def test_find_embeddings_ignores_rehash_mismatch(store: ChromaVectorStore) -> None:
    content = "honest-body"
    store.upsert([make_embedded(content=content, embedding_profile=PROFILE)])
    record_id = _derive_id(make_chunk(content=content))
    raw = store._collection.get(
        ids=[record_id], include=["metadatas", "embeddings"]
    )
    metadata = dict(raw["metadatas"][0])
    embedding = list(raw["embeddings"][0])
    store._collection.delete(ids=[record_id])
    store._collection.add(
        ids=[record_id],
        embeddings=[embedding],
        documents=["tampered-body"],
        metadatas=[metadata],
    )
    assert store.find_embeddings([_hash(content)], PROFILE) == {}


def test_find_embeddings_ignores_invalid_vector_but_keeps_valid_sibling() -> None:
    content = "shared-body"
    digest = _hash(content)
    store = InMemoryVectorStore()
    good = EmbeddedChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(
                SourceReference("good", SourceType.KNOWLEDGE_DOCUMENT)
            ),
            index=0,
            content=content,
        ),
        vector=list(ALIGNED),
        embedding_profile=PROFILE,
    )
    bad = EmbeddedChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(
                SourceReference("bad", SourceType.KNOWLEDGE_DOCUMENT)
            ),
            index=0,
            content=content,
        ),
        vector=list(ORTHOGONAL),
        embedding_profile=PROFILE,
    )
    store.upsert([good, bad])
    store.records[("knowledge_document", "bad", 0)] = EmbeddedChunk(
        chunk=bad.chunk,
        vector=[float("nan"), 0.0, 0.0],
        embedding_profile=PROFILE,
    )
    found = store.find_embeddings([digest], PROFILE)
    assert tuple(found[digest]) == ALIGNED


def test_find_embeddings_misses_when_valid_candidates_conflict(
    store: ChromaVectorStore,
) -> None:
    content = "shared-body"
    digest = _hash(content)
    store.upsert(
        [
            make_embedded(
                source_id="a",
                content=content,
                embedding_profile=PROFILE,
                vector=ALIGNED,
            ),
            make_embedded(
                source_id="b",
                content=content,
                embedding_profile=PROFILE,
                vector=ORTHOGONAL,
            ),
        ]
    )
    assert store.find_embeddings([digest], PROFILE) == {}


def test_find_embeddings_collapses_identical_valid_duplicates(
    store: ChromaVectorStore,
) -> None:
    content = "shared-body"
    digest = _hash(content)
    store.upsert(
        [
            make_embedded(
                source_id="a",
                content=content,
                embedding_profile=PROFILE,
                vector=ALIGNED,
            ),
            make_embedded(
                source_id="b",
                content=content,
                embedding_profile=PROFILE,
                vector=ALIGNED,
            ),
        ]
    )
    found = store.find_embeddings([digest], PROFILE)
    assert tuple(found[digest]) == ALIGNED


def test_find_embeddings_rejects_non_string_profile(store: ChromaVectorStore) -> None:
    with pytest.raises(Exception, match="embedding_profile"):
        store.find_embeddings(["abc"], 123)  # type: ignore[arg-type]


def test_in_memory_find_embeddings_matches_chroma_semantics() -> None:
    store = InMemoryVectorStore()
    content = "mem-body"
    store.upsert(
        [
            EmbeddedChunk(
                chunk=DocumentChunk(
                    metadata=SourceMetadata(
                        SourceReference("doc", SourceType.KNOWLEDGE_DOCUMENT)
                    ),
                    index=0,
                    content=content,
                ),
                vector=list(ALIGNED),
                embedding_profile=PROFILE,
            )
        ]
    )
    found = store.find_embeddings([_hash(content)], PROFILE)
    assert tuple(found[_hash(content)]) == ALIGNED
    assert store.find_embeddings([_hash(content)], "other") == {}


def test_dual_write_find_embeddings_delegates_to_vector_only() -> None:
    vector = InMemoryVectorStore()
    lexical = InMemoryLexicalIndex()
    store = DualWriteVectorStore(vector, lexical)
    content = "dual-body"
    item = EmbeddedChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(
                SourceReference("doc", SourceType.KNOWLEDGE_DOCUMENT)
            ),
            index=0,
            content=content,
        ),
        vector=list(ALIGNED),
        embedding_profile=PROFILE,
    )
    store.upsert([item])
    # Lexical-only sibling must not affect lookup.
    lexical.upsert(
        [
            EmbeddedChunk(
                chunk=DocumentChunk(
                    metadata=SourceMetadata(
                        SourceReference("ghost", SourceType.KNOWLEDGE_DOCUMENT)
                    ),
                    index=0,
                    content=content,
                ),
                vector=list(ORTHOGONAL),
                embedding_profile=PROFILE,
            )
        ]
    )
    found = store.find_embeddings([_hash(content)], PROFILE)
    assert tuple(found[_hash(content)]) == ALIGNED
