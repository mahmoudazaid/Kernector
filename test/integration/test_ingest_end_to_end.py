"""End-to-end ingest proof: the real Chroma adapter, no network, no seed corpus.

`ChromaSettings` is constructed directly and `load_settings()` is never called
here: it still merges `.env` into the environment (`override=False`), so any
key this test does not set itself would come from a developer's file and could
redirect where this test writes (§3.1).

Embedding goes through `StubEmbeddingModel`, so the pipeline is exercised
end-to-end without an external API. Every chunk count asserted below is sliced
by hand from the fixture text against the window in use — never read back from
the value the use case produced.
"""

from pathlib import Path

import pytest

from application.contracts import IngestRequest
from application.ingest_knowledge import IngestKnowledge
from domain.knowledge import (
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from infrastructure.config import ChromaSettings
from infrastructure.vectorstore.chroma import ChromaVectorStore
from test.doubles import RecordingEmbeddingModel, StubEmbeddingModel, vector_for

COLLECTION = "kernector_knowledge"
CHUNK_SIZE = 10
CHUNK_OVERLAP = 2
# Any non-zero vector of the stub's width; `search` needs a probe, not a match.
PROBE = vector_for("probe")

# 26 characters. Step 8, so the windows are [0:10], [8:18], [16:26] = 3 chunks.
CONTENT_A = "abcdefghijklmnopqrstuvwxyz"
# 18 characters. Windows [0:10], [8:18] = 2 chunks.
CONTENT_B = "0123456789ABCDEFGH"

# A window wider than CONTENT_A collapses it to one chunk.
WIDE_CHUNK_SIZE = 30


def _settings(path: Path) -> ChromaSettings:
    return ChromaSettings(persist_path=path, collection=COLLECTION)


def _document(source_id: str, content: str) -> SourceDocument:
    return SourceDocument(
        SourceMetadata(SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT)),
        content,
    )


def _both_documents() -> IngestRequest:
    return IngestRequest(
        documents=[_document("doc-a", CONTENT_A), _document("doc-b", CONTENT_B)]
    )


def _use_case(
    store: ChromaVectorStore,
    *,
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> IngestKnowledge:
    return IngestKnowledge(
        StubEmbeddingModel(),
        store,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        embedding_profile="test-profile",
    )


def _record_count(store: ChromaVectorStore) -> int:
    """Records held, counted through the port rather than the vendor client."""
    return len(store.search(PROBE, 1000))


def _identities(store: ChromaVectorStore) -> list[tuple[str, int]]:
    """Every record's `(source_id, chunk_index)`, read back through `search`."""
    return sorted(
        (scored.chunk.reference.source_id, scored.chunk.index)
        for scored in store.search(PROBE, 1000)
    )


@pytest.fixture
def store(tmp_path: Path) -> ChromaVectorStore:
    return ChromaVectorStore(_settings(tmp_path / "chroma"))


@pytest.fixture
def ingested(store: ChromaVectorStore) -> ChromaVectorStore:
    """A real store already holding both documents at the default window."""
    _use_case(store).execute(_both_documents())
    return store


def test_ingest_stores_the_hand_computed_chunk_count(
    store: ChromaVectorStore,
) -> None:
    response = _use_case(store).execute(_both_documents())

    # 3 for doc-a plus 2 for doc-b, sliced by hand against size 10 / overlap 2.
    assert response.chunk_count == 5
    assert _record_count(store) == 5
    assert response.accepted_ids == ("doc-a", "doc-b")
    assert _identities(store) == [
        ("doc-a", 0),
        ("doc-a", 1),
        ("doc-a", 2),
        ("doc-b", 0),
        ("doc-b", 1),
    ]


def test_re_ingesting_unchanged_inputs_converges_on_the_same_count(
    ingested: ChromaVectorStore,
) -> None:
    response = _use_case(ingested).execute(_both_documents())

    assert response.chunk_count == 5
    assert _record_count(ingested) == 5


def test_re_ingesting_with_a_wider_window_removes_stale_chunks(
    ingested: ChromaVectorStore,
) -> None:
    response = _use_case(
        ingested, chunk_size=WIDE_CHUNK_SIZE, chunk_overlap=0
    ).execute(IngestRequest(documents=[_document("doc-a", CONTENT_A)]))

    assert response.chunk_count == 1
    # doc-a's indexes 1 and 2 are gone, so what remains is 1 + doc-b's 2.
    assert _record_count(ingested) == 3
    assert ("doc-a", 1) not in _identities(ingested)
    assert ("doc-a", 2) not in _identities(ingested)


def test_sources_absent_from_the_request_remain_present(
    ingested: ChromaVectorStore,
) -> None:
    _use_case(ingested, chunk_size=WIDE_CHUNK_SIZE, chunk_overlap=0).execute(
        IngestRequest(documents=[_document("doc-a", CONTENT_A)])
    )

    assert _identities(ingested) == [("doc-a", 0), ("doc-b", 0), ("doc-b", 1)]


def test_the_final_state_persists_after_reopening_the_store(
    tmp_path: Path, ingested: ChromaVectorStore
) -> None:
    """Reopened on the same path, per the plan's acceptance proof.

    Same-process reopen, so chromadb's cached client system is in play. True
    cross-process durability is proven by
    `test/infrastructure/vectorstore/test_chroma.py::test_records_survive_a_process_restart`,
    which this deliberately does not duplicate.
    """
    _use_case(ingested, chunk_size=WIDE_CHUNK_SIZE, chunk_overlap=0).execute(
        IngestRequest(documents=[_document("doc-a", CONTENT_A)])
    )

    reopened = ChromaVectorStore(_settings(tmp_path / "chroma"))

    assert _record_count(reopened) == 3
    assert _identities(reopened) == [("doc-a", 0), ("doc-b", 0), ("doc-b", 1)]


_MARKDOWN_SECTIONS = [
    "# Intro\n\nAAA AAA AAA AAA AAA.\n\n",
    "## One\n\nBBB BBB BBB BBB BBB.\n\n",
    "## Two\n\nCCC CCC CCC CCC CCC.\n\n",
    "## Three\n\nDDD DDD DDD DDD DDD.\n\n",
    "## Four\n\nEEE EEE EEE EEE EEE.\n\n",
    "## Five\n\nFFF FFF FFF FFF FFF.\n\n",
    "## Six\n\nGGG GGG GGG GGG GGG.\n\n",
    "## Seven\n\nHHH HHH HHH HHH HHH.\n\n",
    "## Eight\n\nIII III III III III.\n\n",
    "## Nine\n\nJJJ JJJ JJJ JJJ JJJ.\n\n",
]


def _markdown_doc(source_id: str, sections: list[str], source_type: SourceType) -> SourceDocument:
    return SourceDocument(
        SourceMetadata(
            SourceReference(source_id, source_type),
            content_format="markdown",
        ),
        "".join(sections),
    )


def test_reingest_changed_markdown_section_embeds_only_that_text(
    store: ChromaVectorStore,
) -> None:
    model = RecordingEmbeddingModel()
    # Size keeps each heading block its own chunk so a one-section edit is local.
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=40,
        chunk_overlap=0,
        embedding_profile="test-profile",
    )
    first = use_case.execute(
        IngestRequest(
            documents=[
                _markdown_doc("md-1", _MARKDOWN_SECTIONS, SourceType.KNOWLEDGE_DOCUMENT)
            ]
        )
    )
    assert first.chunk_count == 10
    model.document_batches.clear()
    changed = list(_MARKDOWN_SECTIONS)
    changed[4] = "## Four\n\nEEE EEE EEE CHANGED EEE.\n\n"
    response = use_case.execute(
        IngestRequest(
            documents=[
                _markdown_doc("md-1", changed, SourceType.KNOWLEDGE_DOCUMENT)
            ]
        )
    )
    flat = [text for batch in model.document_batches for text in batch]
    assert len(flat) == 1
    assert "CHANGED" in flat[0]
    assert response.chunks_embedded == 1
    assert response.chunks_reused == 9
    assert response.chunk_count == 10


def test_drive_and_github_identical_content_embed_once(
    store: ChromaVectorStore,
) -> None:
    model = RecordingEmbeddingModel()
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=30,
        chunk_overlap=0,
        embedding_profile="test-profile",
    )
    body = "shared-body-across-providers!"
    drive = SourceDocument(
        SourceMetadata(SourceReference("drive-1", SourceType.GOOGLE_DRIVE)),
        body,
    )
    github = SourceDocument(
        SourceMetadata(SourceReference("gh-1", SourceType.GITHUB)),
        body,
    )
    first = use_case.execute(IngestRequest(documents=[drive]))
    texts_after_first = [
        text for batch in model.document_batches for text in batch
    ]
    second = use_case.execute(IngestRequest(documents=[github]))
    all_texts = [text for batch in model.document_batches for text in batch]
    assert texts_after_first == [body]
    assert all_texts == [body]
    assert first.chunks_embedded == 1
    assert second.chunks_embedded == 0
    assert second.chunks_reused == 1
    assert {source_id for source_id, _ in _identities(store)} >= {"drive-1", "gh-1"}
    store.delete_source(drive.metadata.reference)
    remaining = {source_id for source_id, _ in _identities(store)}
    assert "drive-1" not in remaining
    assert "gh-1" in remaining


def test_keep_separate_second_identity_reuses_embeddings(
    store: ChromaVectorStore,
) -> None:
    model = RecordingEmbeddingModel()
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=30,
        chunk_overlap=0,
        embedding_profile="test-profile",
    )
    body = "upload-keep-separate-body!!!"
    first = use_case.execute(
        IngestRequest(documents=[_document("upload-a", body)])
    )
    model.document_batches.clear()
    second = use_case.execute(
        IngestRequest(documents=[_document("upload-b", body)])
    )
    assert first.chunks_embedded == 1
    assert model.document_batches == []
    assert second.chunks_embedded == 0
    assert second.chunks_reused == second.chunk_count
    assert {source_id for source_id, _ in _identities(store)} == {
        "upload-a",
        "upload-b",
    }
