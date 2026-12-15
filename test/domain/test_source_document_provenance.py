"""SourceDocument optional location_provenance + fingerprint matrix (#698)."""

from __future__ import annotations

from domain.citations.location import PageLocation
from domain.citations.provenance import (
    segments_provenance,
)
from domain.knowledge import (
    ProcessingProfile,
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
    fingerprint_metadata,
    fingerprint_text,
)


def _metadata(source_id: str = "doc-1") -> SourceMetadata:
    return SourceMetadata(
        SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
        title="Guide",
        provider="test",
        content_format="text",
    )


def _profile() -> ProcessingProfile:
    return ProcessingProfile(
        chunker_version="v1",
        chunk_size=100,
        chunk_overlap=10,
        embedding_model='{"provider":"fake","model":"m"}',
    )


def test_source_document_defaults_provenance_absent() -> None:
    document = SourceDocument(_metadata(), "hello world")
    assert document.location_provenance is None


def test_source_document_stores_raw_malformed_provenance_without_reject() -> None:
    """Create-time must not Protocol-check or call accept (#698 finding 1)."""
    document = SourceDocument(
        _metadata(),
        "hello world",
        location_provenance=object(),
    )
    assert document.location_provenance is not None


def test_source_document_stores_valid_raw_provenance() -> None:
    loc = PageLocation(page=1)
    raw = segments_provenance(((0, 5, loc),))
    document = SourceDocument(
        _metadata(),
        "hello world",
        location_provenance=raw,
    )
    assert document.location_provenance is raw


def test_fingerprint_matrix_ignores_provenance() -> None:
    """Absent / empty / valid / rejected-shaped provenance → same fingerprints."""
    content = "same content for all variants\n"
    meta = _metadata()
    profile = _profile()
    loc = PageLocation(page=1)

    variants = [
        None,
        segments_provenance(()),
        segments_provenance(((0, 4, loc),)),
        object(),  # would soft-reject at ingest; still attachable
    ]

    text_fps = []
    meta_fps = []
    profile_fps = []
    for provenance in variants:
        document = SourceDocument(
            meta, content, location_provenance=provenance
        )
        text_fps.append(fingerprint_text(document.content))
        meta_fps.append(fingerprint_metadata(document.metadata))
        profile_fps.append(profile.fingerprint)

    assert len(set(text_fps)) == 1
    assert len(set(meta_fps)) == 1
    assert len(set(profile_fps)) == 1
    # Provenance must not be part of content/metadata hashing inputs.
    assert fingerprint_text(content) == text_fps[0]
    assert fingerprint_metadata(meta) == meta_fps[0]
