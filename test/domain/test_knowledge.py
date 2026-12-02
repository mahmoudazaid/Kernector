"""Unit tests for the knowledge-domain entities."""

import pytest

from domain.errors import DomainValidationError
from domain.knowledge import (
    DocumentChunk,
    EmbeddedChunk,
    ScoredChunk,
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
)

BLANK = ["", "   ", "\n"]


def metadata(source_id: str = "doc-1", **kwargs: object) -> SourceMetadata:
    """A minimal valid SourceMetadata."""
    reference = SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT)
    return SourceMetadata(reference, **kwargs)


def chunk(source_id: str = "doc-1", index: int = 0) -> DocumentChunk:
    """A minimal valid DocumentChunk."""
    return DocumentChunk(metadata(source_id), index, "chunk text")


def test_ticket_is_not_defined_in_domain_knowledge() -> None:
    import domain.knowledge as knowledge

    assert not hasattr(knowledge, "Ticket")


def test_source_type_has_no_ticket_member() -> None:
    assert not hasattr(SourceType, "TICKET")


def test_hub_source_types_are_explicit_members() -> None:
    from domain.knowledge import HUB_SOURCE_TYPES

    assert HUB_SOURCE_TYPES == frozenset(
        {
            SourceType.KNOWLEDGE_DOCUMENT,
            SourceType.GOOGLE_DRIVE,
            SourceType.GITHUB,
            SourceType.JIRA,
        }
    )


def test_jira_source_type_value_is_stable() -> None:
    assert SourceType.JIRA == "jira"


def test_hub_source_type_schema_matches_hub_source_types() -> None:
    from domain.knowledge import HUB_SOURCE_TYPES
    from presentation.http.schemas import HubSourceType

    assert frozenset(HubSourceType) == HUB_SOURCE_TYPES


def test_valid_source_document_is_accepted() -> None:
    document = SourceDocument(metadata(), "Exploratory testing guidance ...")
    assert document.source_id == "doc-1"
    assert document.reference.source_type == SourceType.KNOWLEDGE_DOCUMENT


def test_source_reference_accepts_opaque_string_source_type() -> None:
    reference = SourceReference("doc-1", "wiki")
    assert reference.source_type == "wiki"


@pytest.mark.parametrize("blank", BLANK)
def test_source_reference_rejects_blank_source_type(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="source_type"):
        SourceReference("doc-1", blank)


@pytest.mark.parametrize("not_a_string", [None, 1, True, ["wiki"], {"kind": "wiki"}])
def test_source_reference_rejects_non_string_source_type(not_a_string: object) -> None:
    with pytest.raises(DomainValidationError, match="source_type"):
        SourceReference("doc-1", not_a_string)  # type: ignore[arg-type]


def test_source_reference_rejects_non_string_source_id_by_type_name() -> None:
    sentinel = "SOURCE-ID-LEAK-SENTINEL"
    with pytest.raises(DomainValidationError) as raised:
        SourceReference([sentinel], SourceType.KNOWLEDGE_DOCUMENT)  # type: ignore[arg-type]
    message = str(raised.value)
    assert sentinel not in message
    assert message == "source_id must be a non-empty string, got list"


@pytest.mark.parametrize("blank", BLANK)
def test_source_document_rejects_blank_identifier(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="source_id"):
        SourceDocument(metadata(blank), "content")


@pytest.mark.parametrize("blank", BLANK)
def test_source_document_rejects_blank_content(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="content"):
        SourceDocument(metadata(), blank)


def test_metadata_rejects_non_reference() -> None:
    with pytest.raises(DomainValidationError, match="reference"):
        SourceMetadata("doc-1")  # type: ignore[arg-type]


def test_metadata_preserves_source_identifier() -> None:
    meta = metadata("doc-42", provider="GITHUB", content_format="markdown")
    assert meta.source_id == "doc-42"
    assert meta.provider == "GITHUB"
    assert meta.extra == {}


def test_valid_chunk_preserves_source_identifier_and_index() -> None:
    chunk = DocumentChunk(metadata("doc-7"), 3, "chunk text")
    assert chunk.source_id == "doc-7"
    assert chunk.index == 3
    assert chunk.reference == SourceReference(
        "doc-7", SourceType.KNOWLEDGE_DOCUMENT
    )


def test_chunk_accepts_zero_index() -> None:
    assert DocumentChunk(metadata(), 0, "chunk text").index == 0


@pytest.mark.parametrize("blank", BLANK)
def test_chunk_rejects_blank_content(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="content"):
        DocumentChunk(metadata(), 0, blank)


def test_chunk_rejects_missing_source_reference() -> None:
    with pytest.raises(DomainValidationError, match="metadata"):
        DocumentChunk(None, 0, "chunk text")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_index", [-1, True, "0", 1.5, None])
def test_chunk_rejects_invalid_index(bad_index: object) -> None:
    with pytest.raises(DomainValidationError, match="index"):
        DocumentChunk(metadata(), bad_index, "chunk text")  # type: ignore[arg-type]


def test_entities_are_immutable() -> None:
    document = SourceDocument(metadata(), "content")
    with pytest.raises(AttributeError):
        document.content = "changed"  # type: ignore[misc]


def test_references_deduplicate_by_value() -> None:
    first = SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)
    second = SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)
    assert {first, second} == {first}


@pytest.mark.parametrize("vector", [[0.1, 0.2], (0.1, 0.2), [0, 1], [-0.5]])
def test_embedded_chunk_accepts_any_numeric_sequence(vector: object) -> None:
    embedded = EmbeddedChunk(chunk("doc-9"), vector)  # type: ignore[arg-type]
    assert embedded.vector == vector
    assert embedded.chunk.source_id == "doc-9"


@pytest.mark.parametrize("not_a_sequence", ["0.1,0.2", b"\x00", 0.5, None, {"a": 1}])
def test_embedded_chunk_rejects_non_sequence_vector(not_a_sequence: object) -> None:
    with pytest.raises(DomainValidationError, match="sequence of floats"):
        EmbeddedChunk(chunk(), not_a_sequence)  # type: ignore[arg-type]


def test_embedded_chunk_rejects_empty_vector() -> None:
    with pytest.raises(DomainValidationError, match="non-empty"):
        EmbeddedChunk(chunk(), [])


@pytest.mark.parametrize("vector", [[True], [0.1, "b"], [None], [0.1, [0.2]]])
def test_embedded_chunk_rejects_non_numeric_elements(vector: object) -> None:
    with pytest.raises(DomainValidationError, match="numeric"):
        EmbeddedChunk(chunk(), vector)  # type: ignore[arg-type]


def test_embedded_chunk_rejects_non_chunk() -> None:
    with pytest.raises(DomainValidationError, match="chunk"):
        EmbeddedChunk(metadata(), [0.1])  # type: ignore[arg-type]


def test_embedded_chunk_allows_missing_embedding_profile_for_legacy() -> None:
    embedded = EmbeddedChunk(chunk(), [0.1])
    assert embedded.embedding_profile is None


def test_embedded_chunk_accepts_non_blank_embedding_profile() -> None:
    embedded = EmbeddedChunk(chunk(), [0.1], embedding_profile="abc123")
    assert embedded.embedding_profile == "abc123"


@pytest.mark.parametrize("blank", BLANK)
def test_embedded_chunk_rejects_blank_embedding_profile(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="embedding_profile"):
        EmbeddedChunk(chunk(), [0.1], embedding_profile=blank)


@pytest.mark.parametrize("score", [0.87, -0.5, 0, 1, -1.0])
def test_scored_chunk_accepts_the_full_similarity_range(score: object) -> None:
    """Cosine similarity spans [-1, 1]; the port is metric-agnostic, so no clamping."""
    assert ScoredChunk(chunk(), score).score == score  # type: ignore[arg-type]


@pytest.mark.parametrize("score", [float("nan"), float("inf"), float("-inf")])
def test_scored_chunk_rejects_non_finite_score(score: float) -> None:
    with pytest.raises(DomainValidationError, match="finite"):
        ScoredChunk(chunk(), score)


@pytest.mark.parametrize("score", [True, "0.5", None, [0.5]])
def test_scored_chunk_rejects_non_numeric_score(score: object) -> None:
    with pytest.raises(DomainValidationError, match="score"):
        ScoredChunk(chunk(), score)  # type: ignore[arg-type]


def test_scored_chunk_rejects_non_chunk() -> None:
    with pytest.raises(DomainValidationError, match="chunk"):
        ScoredChunk(metadata(), 0.5)  # type: ignore[arg-type]


def test_retrieval_entities_are_immutable() -> None:
    embedded = EmbeddedChunk(chunk(), [0.1])
    scored = ScoredChunk(chunk(), 0.5)
    with pytest.raises(AttributeError):
        embedded.vector = [0.2]  # type: ignore[misc]
    with pytest.raises(AttributeError):
        scored.score = 0.9  # type: ignore[misc]


def test_embedded_chunk_rejects_wrong_chunk_type_without_leaking_content() -> None:
    """Validation messages name the type; corpus text must not appear in str(exc)."""
    sentinel = "CORPUS-LEAK-SENTINEL"
    nested = DocumentChunk(metadata(), 0, sentinel)
    impostor = ScoredChunk(nested, 0.5)
    with pytest.raises(DomainValidationError) as raised:
        EmbeddedChunk(impostor, [0.1])  # type: ignore[arg-type]
    message = str(raised.value)
    assert sentinel not in message
    assert "ScoredChunk" in message
    assert "DocumentChunk" in message


def test_scored_chunk_rejects_non_finite_score_without_repr() -> None:
    with pytest.raises(DomainValidationError) as raised:
        ScoredChunk(chunk(), float("nan"))
    message = str(raised.value)
    assert "nan" in message.lower()
    assert "finite" in message


def test_chunk_rejects_negative_index_keeps_number() -> None:
    with pytest.raises(DomainValidationError) as raised:
        DocumentChunk(metadata(), -5, "chunk text")
    message = str(raised.value)
    assert "-5" in message


def test_chunk_page_accepts_valid_tuple() -> None:
    from domain.knowledge import ChunkPage

    page = ChunkPage(chunks=(chunk(),), has_more=False)
    assert page.has_more is False
    assert len(page.chunks) == 1


def test_chunk_page_rejects_non_tuple_chunks() -> None:
    from domain.knowledge import ChunkPage

    with pytest.raises(DomainValidationError, match="chunks"):
        ChunkPage(chunks=[chunk()], has_more=False)  # type: ignore[arg-type]


def test_chunk_page_rejects_non_bool_has_more() -> None:
    from domain.knowledge import ChunkPage

    with pytest.raises(DomainValidationError, match="has_more"):
        ChunkPage(chunks=(), has_more=1)  # type: ignore[arg-type]
