"""Cross-workspace Chroma + BM25 isolation (#448)."""

from __future__ import annotations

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
from infrastructure.vectorstore.dual_write import DualWriteVectorStore
from infrastructure.vectorstore.workspace_path import workspace_chroma_persist_path

COLLECTION = "kernector_knowledge"
ALIGNED = (1.0, 0.0, 0.0)
ORTHOGONAL = (0.0, 1.0, 0.0)


def _store(root: Path, workspace_id: str) -> DualWriteVectorStore:
    path = workspace_chroma_persist_path(root, workspace_id)
    chroma = ChromaVectorStore(ChromaSettings(persist_path=path, collection=COLLECTION))
    lexical = Bm25LexicalIndex()
    for page in chroma.iter_lexical_chunk_pages():
        lexical.ingest(page)
    lexical.rebuild()
    return DualWriteVectorStore(chroma, lexical)


def _embed(
    source_id: str,
    content: str,
    vector: tuple[float, ...] = ALIGNED,
) -> EmbeddedChunk:
    chunk = DocumentChunk(
        metadata=SourceMetadata(
            SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT)
        ),
        index=0,
        content=content,
    )
    return EmbeddedChunk(chunk=chunk, vector=list(vector))


def test_same_source_id_isolated_across_workspaces(tmp_path: Path) -> None:
    root = tmp_path / "chroma"
    store_a = _store(root, "ws_a")
    store_b = _store(root, "ws_b")
    store_a.upsert([_embed("shared-doc", "alpha unique-a-token")])
    store_b.upsert([_embed("shared-doc", "beta unique-b-token")])

    hits_a = store_a.search(ALIGNED, 5)
    hits_b = store_b.search(ALIGNED, 5)
    assert {h.chunk.content for h in hits_a} == {"alpha unique-a-token"}
    assert {h.chunk.content for h in hits_b} == {"beta unique-b-token"}

    assert store_a.lexical.search("unique-a-token", 5)[0].chunk.content == (
        "alpha unique-a-token"
    )
    assert all(
        "unique-b-token" not in h.chunk.content
        for h in store_a.lexical.search("unique-b-token", 5)
    )
    assert store_b.lexical.search("unique-b-token", 5)[0].chunk.content == (
        "beta unique-b-token"
    )


def test_delete_in_one_workspace_does_not_affect_other(tmp_path: Path) -> None:
    root = tmp_path / "chroma"
    store_a = _store(root, "ws_a")
    store_b = _store(root, "ws_b")
    ref = SourceReference("shared-doc", SourceType.KNOWLEDGE_DOCUMENT)
    store_a.upsert([_embed("shared-doc", "keep-a")])
    store_b.upsert([_embed("shared-doc", "keep-b")])

    store_a.delete_source(ref)

    assert store_a.search(ALIGNED, 5) == ()
    assert store_a.lexical.search("keep-a", 5) == ()
    assert store_b.search(ALIGNED, 5)[0].chunk.content == "keep-b"
    assert store_b.lexical.search("keep-b", 5)[0].chunk.content == "keep-b"


def test_replace_in_one_workspace_leaves_other_unchanged(tmp_path: Path) -> None:
    root = tmp_path / "chroma"
    store_a = _store(root, "ws_a")
    store_b = _store(root, "ws_b")
    store_a.upsert([_embed("shared-doc", "old-a")])
    store_b.upsert([_embed("shared-doc", "stable-b")])

    store_a.upsert([_embed("shared-doc", "new-a")])

    assert store_a.search(ALIGNED, 5)[0].chunk.content == "new-a"
    assert store_a.lexical.search("new-a", 5)[0].chunk.content == "new-a"
    assert store_b.search(ALIGNED, 5)[0].chunk.content == "stable-b"
    assert store_b.lexical.search("stable-b", 5)[0].chunk.content == "stable-b"


def test_cold_restart_hydrates_only_that_workspace(tmp_path: Path) -> None:
    root = tmp_path / "chroma"
    first_a = _store(root, "ws_a")
    first_b = _store(root, "ws_b")
    first_a.upsert([_embed("shared-doc", "persist-a", ORTHOGONAL)])
    first_b.upsert([_embed("shared-doc", "persist-b")])
    del first_a, first_b

    restarted_a = _store(root, "ws_a")
    restarted_b = _store(root, "ws_b")
    assert restarted_a.search(ORTHOGONAL, 5)[0].chunk.content == "persist-a"
    assert restarted_b.search(ALIGNED, 5)[0].chunk.content == "persist-b"
    assert restarted_a.lexical.search("persist-a", 5)[0].chunk.content == "persist-a"
    assert all(
        "persist-b" not in h.chunk.content
        for h in restarted_a.lexical.search("persist-b", 5)
    )
