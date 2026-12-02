"""Behavior of the IngestKnowledge use case, observed through ports only."""

import logging

import pytest

from application import observability
from application.contracts import IngestRequest
from application.errors import ApplicationValidationError
from application.ingest_knowledge import (
    DuplicateSourceReferenceError,
    IngestFailure,
    IngestKnowledge,
)
from domain.knowledge import (
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from domain.knowledge import chunk_content_sha256
from test.doubles import (
    EmbeddingUnavailable,
    FailingEmbeddingModel,
    InMemoryVectorStore,
    RecordingEmbeddingModel,
    StubEmbeddingModel,
    WrongLengthEmbeddingModel,
    vector_for,
)
from test.log_record import flatten_log_record, operation_payload, operation_records
CHUNK_SIZE = 10
CHUNK_OVERLAP = 2
# 26 characters. Size 10 with overlap 2 gives step 8, so the windows are
# [0:10], [8:18], [16:26] -> exactly 3 chunks, the last one filling the tail.
CONTENT = "abcdefghijklmnopqrstuvwxyz"


def _document(
    source_id: str = "doc-1",
    content: str = CONTENT,
    *,
    source_type: str = SourceType.KNOWLEDGE_DOCUMENT,
) -> SourceDocument:
    return SourceDocument(
        SourceMetadata(SourceReference(source_id, source_type)),
        content,
    )


def _use_case(
    store: InMemoryVectorStore,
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


def test_a_single_document_is_chunked_embedded_and_stored() -> None:
    store = InMemoryVectorStore()

    response = _use_case(store).execute(IngestRequest(documents=[_document()]))

    assert response.accepted_ids == ("doc-1",)
    assert response.chunk_count == 3
    assert len(store.records) == 3


def test_every_stored_chunk_is_paired_with_its_own_vector() -> None:
    store = InMemoryVectorStore()

    _use_case(store).execute(IngestRequest(documents=[_document()]))

    # The three windows of CONTENT at size 10 / overlap 2, sliced by hand.
    expected = {0: "abcdefghij", 1: "ijklmnopqr", 2: "qrstuvwxyz"}
    stored = {record.chunk.index: record for record in store.records.values()}

    assert stored.keys() == expected.keys()
    for index, content in expected.items():
        assert stored[index].chunk.content == content
        assert list(stored[index].vector) == vector_for(content)


@pytest.mark.parametrize("offset", [-1, 1])
def test_a_wrong_length_embedding_result_is_rejected_before_any_write(
    offset: int,
) -> None:
    store = InMemoryVectorStore()
    use_case = IngestKnowledge(
        WrongLengthEmbeddingModel(offset),
        store,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        embedding_profile="test-profile",
    )

    with pytest.raises(ApplicationValidationError, match="embedding"):
        use_case.execute(IngestRequest(documents=[_document()]))

    assert store.records == {}


def test_duplicate_source_references_in_one_request_are_rejected(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryVectorStore()
    sentinel = "DUP-SOURCE-LEAK-SENTINEL"

    with caplog.at_level(logging.ERROR, logger="application.ingest_knowledge"):
        with pytest.raises(DuplicateSourceReferenceError) as raised:
            _use_case(store).execute(
                IngestRequest(
                    documents=[
                        _document(sentinel),
                        _document(sentinel, content="other body"),
                    ]
                )
            )

    message = str(raised.value)
    assert sentinel not in message
    assert raised.value.source_id == sentinel
    assert raised.value.source_type == SourceType.KNOWLEDGE_DOCUMENT
    assert store.records == {}
    records = operation_records(caplog.records, operation="ingest")
    assert len(records) == 1
    payload = operation_payload(records[0])
    assert payload["outcome"] == "error"
    assert payload["error_type"] == "DuplicateSourceReferenceError"
    assert payload["source_id"] == sentinel


def test_the_same_source_id_under_two_source_types_is_not_a_duplicate() -> None:
    store = InMemoryVectorStore()

    response = _use_case(store).execute(
        IngestRequest(
            documents=[
                _document("shared", source_type="knowledge_document"),
                _document("shared", source_type="connector_feed"),
            ]
        )
    )

    assert response.accepted_ids == ("shared", "shared")
    assert len(store.records) == 6
    kinds = {key[0] for key in store.records}
    assert kinds == {"knowledge_document", "connector_feed"}


def test_deletion_is_scoped_to_the_complete_source_reference() -> None:
    store = InMemoryVectorStore()
    _use_case(store).execute(
        IngestRequest(
            documents=[
                _document("shared", source_type="knowledge_document"),
                _document("shared", source_type="connector_feed"),
            ]
        )
    )
    assert len(store.records) == 6

    _use_case(store, chunk_size=30, chunk_overlap=0).execute(
        IngestRequest(
            documents=[_document("shared", source_type="knowledge_document")]
        )
    )

    # knowledge_document collapsed to one chunk; connector_feed's three survive.
    assert len(store.records) == 4
    assert sorted(
        (key[0], key[1], key[2]) for key in store.records
    ) == [
        ("connector_feed", "shared", 0),
        ("connector_feed", "shared", 1),
        ("connector_feed", "shared", 2),
        ("knowledge_document", "shared", 0),
    ]


def test_re_ingesting_with_fewer_chunks_removes_the_stale_ones() -> None:
    store = InMemoryVectorStore()
    request = IngestRequest(documents=[_document()])
    _use_case(store).execute(request)
    assert len(store.records) == 3

    # CONTENT is 26 characters, so a 30-character window yields one chunk.
    response = _use_case(store, chunk_size=30, chunk_overlap=0).execute(request)

    assert response.chunk_count == 1
    assert len(store.records) == 1
    assert [record.chunk.index for record in store.records.values()] == [0]


def test_re_ingesting_unchanged_content_converges_on_the_same_count() -> None:
    store = InMemoryVectorStore()
    request = IngestRequest(documents=[_document()])

    first = _use_case(store).execute(request)
    second = _use_case(store).execute(request)

    assert first.chunk_count == 3
    assert second.chunk_count == 3
    assert len(store.records) == 3


def test_re_ingesting_one_source_leaves_other_sources_untouched() -> None:
    store = InMemoryVectorStore()
    _use_case(store).execute(
        IngestRequest(documents=[_document("doc-1"), _document("doc-2")])
    )
    assert len(store.records) == 6

    _use_case(store, chunk_size=30, chunk_overlap=0).execute(
        IngestRequest(documents=[_document("doc-1")])
    )

    # doc-1 collapsed to one chunk; doc-2's three are absent from the request
    # and must survive untouched: 1 + 3.
    assert len(store.records) == 4
    assert sorted(
        (record.chunk.reference.source_id, record.chunk.index)
        for record in store.records.values()
    ) == [("doc-1", 0), ("doc-2", 0), ("doc-2", 1), ("doc-2", 2)]


def test_an_embedding_failure_preserves_previously_stored_data() -> None:
    store = InMemoryVectorStore()
    _use_case(store).execute(IngestRequest(documents=[_document()]))
    before = dict(store.records)
    assert len(before) == 3

    failing = IngestKnowledge(
        FailingEmbeddingModel(),
        store,
        chunk_size=30,
        chunk_overlap=0,
        embedding_profile="test-profile",
    )
    with pytest.raises(IngestFailure) as raised:
        failing.execute(IngestRequest(documents=[_document()]))

    assert raised.value.vector_mutation_started is False
    assert isinstance(raised.value.__cause__, EmbeddingUnavailable)
    assert store.records == before


def test_ingest_success_logs_counts_without_document_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryVectorStore()
    secret = "CONFIDENTIAL_" + CONTENT  # same chunk geometry as CONTENT → 3 chunks
    _bound, token = observability.bind_request_id("req-ingest-1")
    try:
        with caplog.at_level(logging.INFO, logger="application.ingest_knowledge"):
            response = _use_case(store).execute(
                IngestRequest(documents=[_document(content=secret)])
            )
    finally:
        observability.reset_request_id(token)

    records = operation_records(caplog.records, operation="ingest")
    assert len(records) == 1
    payload = operation_payload(records[0])
    assert payload["outcome"] == "success"
    assert payload["request_id"] == "req-ingest-1"
    assert payload["source_count"] == 1
    assert payload["chunk_count"] == response.chunk_count
    assert payload["chunks_embedded"] == response.chunks_embedded
    assert payload["chunks_reused"] == response.chunks_reused
    assert payload["source_type"] == "knowledge_document"
    flat = flatten_log_record(records[0])
    assert secret not in flat
    assert "CONFIDENTIAL_" not in flat


def test_ingest_failure_logs_error_type_without_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryVectorStore()
    failing = IngestKnowledge(
        FailingEmbeddingModel(),
        store,
        chunk_size=30,
        chunk_overlap=0,
        embedding_profile="test-profile",
    )
    with caplog.at_level(logging.ERROR, logger="application.ingest_knowledge"):
        with pytest.raises(IngestFailure) as raised:
            failing.execute(
                IngestRequest(
                    documents=[_document(content="abcdefghijklmnopqrstuvwxyz")]
                )
            )

    leak = str(raised.value)
    records = operation_records(caplog.records, operation="ingest")
    assert len(records) == 1
    payload = operation_payload(records[0])
    assert payload["outcome"] == "error"
    assert payload["error_type"] == "IngestFailure"
    assert records[0].exc_info is None
    flat = flatten_log_record(records[0])
    assert leak not in flat
    assert "abcdefghijklmnopqrstuvwxyz" not in flat


PROFILE = "test-profile"


def test_blank_embedding_profile_fails_before_side_effects() -> None:
    store = InMemoryVectorStore()
    model = RecordingEmbeddingModel()
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        embedding_profile=" ",
    )
    with pytest.raises(ApplicationValidationError, match="embedding_profile"):
        use_case.execute(IngestRequest(documents=[_document()]))
    assert store.records == {}
    assert model.document_batches == []


def test_reingest_embeds_only_changed_chunk_text() -> None:
    store = InMemoryVectorStore()
    model = RecordingEmbeddingModel()
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        embedding_profile=PROFILE,
    )
    use_case.execute(IngestRequest(documents=[_document()]))
    model.document_batches.clear()
    # Change only the last window's unique suffix while keeping early windows.
    changed = "abcdefghijklmnopqrstuvWXYZ"
    response = use_case.execute(
        IngestRequest(documents=[_document(content=changed)])
    )
    # Hand windows: [0:10]=abcdefghij, [8:18]=ijklmnopqr, [16:26]=qrstuvWXYZ
    assert model.document_batches == [["qrstuvWXYZ"]]
    assert response.chunks_embedded == 1
    assert response.chunks_reused == 2
    assert response.chunk_count == 3


def test_identical_texts_in_one_request_dedupe_and_fan_out() -> None:
    store = InMemoryVectorStore()
    model = RecordingEmbeddingModel()
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=30,
        chunk_overlap=0,
        embedding_profile=PROFILE,
    )
    response = use_case.execute(
        IngestRequest(
            documents=[
                _document("a", content="same-body-content-here!!!!"),
                _document("b", content="same-body-content-here!!!!"),
            ]
        )
    )
    assert model.document_batches == [["same-body-content-here!!!!"]]
    assert response.chunk_count == 2
    assert response.chunks_embedded == 1
    assert response.chunks_reused == 1


def test_fully_reused_ingest_makes_zero_embedding_invocations() -> None:
    store = InMemoryVectorStore()
    model = RecordingEmbeddingModel()
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        embedding_profile=PROFILE,
    )
    use_case.execute(IngestRequest(documents=[_document()]))
    model.document_batches.clear()
    response = use_case.execute(IngestRequest(documents=[_document()]))
    assert model.document_batches == []
    assert response.chunks_embedded == 0
    assert response.chunks_reused == 3


def test_different_embedding_profile_reembeds_everything() -> None:
    store = InMemoryVectorStore()
    first = IngestKnowledge(
        StubEmbeddingModel(),
        store,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        embedding_profile="profile-a",
    )
    first.execute(IngestRequest(documents=[_document()]))
    model = RecordingEmbeddingModel()
    second = IngestKnowledge(
        model,
        store,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        embedding_profile="profile-b",
    )
    response = second.execute(IngestRequest(documents=[_document()]))
    assert len(model.document_batches) == 1
    assert len(model.document_batches[0]) == 3
    assert response.chunks_embedded == 3
    assert response.chunks_reused == 0


def test_fixed_size_chunker_shift_misses_shifted_chunks() -> None:
    """Inserting at the start of plain text shifts fixed windows → reuse misses."""
    store = InMemoryVectorStore()
    model = RecordingEmbeddingModel()
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        embedding_profile=PROFILE,
    )
    use_case.execute(IngestRequest(documents=[_document()]))
    model.document_batches.clear()
    shifted = "X" + CONTENT
    response = use_case.execute(
        IngestRequest(documents=[_document(content=shifted)])
    )
    # All windows move; expect a full re-embed of unique shifted texts.
    assert response.chunks_reused < response.chunk_count
    assert response.chunks_embedded >= 1
    assert sum(len(batch) for batch in model.document_batches) == response.chunks_embedded


def test_find_embeddings_failure_embeds_unique_hashes_and_logs_unavailable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryVectorStore()

    def boom(_hashes, _profile):  # type: ignore[no-untyped-def]
        raise RuntimeError("chroma unavailable")

    store.find_embeddings = boom  # type: ignore[method-assign]
    model = RecordingEmbeddingModel()
    use_case = IngestKnowledge(
        model,
        store,
        chunk_size=30,
        chunk_overlap=0,
        embedding_profile=PROFILE,
    )
    with caplog.at_level(logging.INFO, logger="application.ingest_knowledge"):
        response = use_case.execute(
            IngestRequest(
                documents=[
                    _document("a", content="same-body-content-here!!!!"),
                    _document("b", content="same-body-content-here!!!!"),
                ]
            )
        )
    assert model.document_batches == [["same-body-content-here!!!!"]]
    assert response.chunks_embedded == 1
    assert response.chunks_reused == 1
    assert response.chunk_count == 2
    unavailable = [
        record
        for record in operation_records(caplog.records, operation="ingest")
        if operation_payload(record).get("outcome") == "embedding_reuse_unavailable"
    ]
    assert len(unavailable) == 1
    success = [
        record
        for record in operation_records(caplog.records, operation="ingest")
        if operation_payload(record).get("outcome") == "success"
    ]
    assert len(success) == 1


def test_lookup_before_mutation_order() -> None:
    store = InMemoryVectorStore()
    events: list[str] = []
    original_find = store.find_embeddings
    original_delete = store.delete_source

    def find_embeddings(hashes, profile):  # type: ignore[no-untyped-def]
        events.append("find")
        return original_find(hashes, profile)

    def delete_source(reference):  # type: ignore[no-untyped-def]
        events.append("delete")
        return original_delete(reference)

    store.find_embeddings = find_embeddings  # type: ignore[method-assign]
    store.delete_source = delete_source  # type: ignore[method-assign]
    _use_case(store).execute(IngestRequest(documents=[_document()]))
    assert events.index("find") < events.index("delete")


def test_dimension_mismatch_cached_vector_is_reembedded() -> None:
    store = InMemoryVectorStore()
    reused = "abcdefghij"
    fresh = "klmnopqrst"
    first = IngestKnowledge(
        StubEmbeddingModel(),
        store,
        chunk_size=10,
        chunk_overlap=0,
        embedding_profile=PROFILE,
    )
    first.execute(
        IngestRequest(documents=[_document("a", content=reused)])
    )
    key = next(iter(store.records))
    planted = store.records[key]
    store.records[key] = type(planted)(
        chunk=planted.chunk,
        vector=[1.0, 2.0],
        embedding_profile=PROFILE,
    )
    model = RecordingEmbeddingModel()
    second = IngestKnowledge(
        model,
        store,
        chunk_size=10,
        chunk_overlap=0,
        embedding_profile=PROFILE,
    )
    # One cached (wrong dim) + one new text so a fresh vector sets expected dim.
    response = second.execute(
        IngestRequest(
            documents=[
                _document("a", content=reused),
                _document("b", content=fresh),
            ]
        )
    )
    flat = [text for batch in model.document_batches for text in batch]
    assert reused in flat
    assert fresh in flat
    assert response.chunks_embedded == 2
    assert response.chunks_reused == 0
    assert all(len(item.vector) == 4 for item in store.records.values())
