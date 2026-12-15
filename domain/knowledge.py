"""Knowledge-domain entities: sources, provenance, and chunks."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field
from datetime import datetime
from enum import StrEnum
from math import isfinite
from typing import Literal

from domain.errors import DomainValidationError

SourceIdentityState = Literal["active", "removed"]
_SOURCE_IDENTITY_STATES = frozenset({"active", "removed"})



class SourceType(StrEnum):
    """Documented well-known source kinds.

    Not a closed validation set for ``SourceReference.source_type`` — connectors
    may introduce other string kinds — but the members below are the stable hub
    and upload vocabulary.
    """

    KNOWLEDGE_DOCUMENT = "knowledge_document"
    GOOGLE_DRIVE = "google_drive"
    GITHUB = "github"
    JIRA = "jira"


STORY_SOURCE_TYPES = frozenset({"story", "user_story"})
"""Source kinds treated as user stories by eval and software-delivery scoring."""

HUB_SOURCE_TYPES = frozenset(
    {
        SourceType.KNOWLEDGE_DOCUMENT,
        SourceType.GOOGLE_DRIVE,
        SourceType.GITHUB,
        SourceType.JIRA,
    }
)
"""Source kinds shown in the shared documents hub and chunk-inspect API.

Explicit members — not ``frozenset(SourceType)`` — so adding a connector kind
to the enum does not silently widen the hub.
"""


class CatalogStatus(StrEnum):
    """Lifecycle status of a catalogued knowledge document."""

    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"
    DEGRADED = "degraded"

def _require_text(value: object, field_name: str) -> None:
    """Reject anything that is not a non-blank string.

    The type check runs before the blankness check so a wrong type is reported
    as a wrong type. Fusing the two would report every rejection as "must be
    non-empty", which is false for an ``int`` and hides what actually arrived.
    """
    if not isinstance(value, str):
        raise DomainValidationError(
            f"{field_name} must be a non-empty string, got {type(value).__name__}"
        )
    if not value.strip():
        raise DomainValidationError(f"{field_name} must be non-empty")


def _require_index(value: object, field_name: str) -> None:
    """Reject anything that is not a non-negative integer."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise DomainValidationError(
            f"{field_name} must be a non-negative integer, "
            f"got {type(value).__name__}"
        )
    if value < 0:
        raise DomainValidationError(
            f"{field_name} must be a non-negative integer, got {value}"
        )

def _require_vector(value: object, field_name: str) -> None:
    """Reject anything that is not a non-empty sequence of numbers."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise DomainValidationError(
            f"{field_name} must be a sequence of floats, "
            f"got {type(value).__name__}"
        )
    if len(value) == 0:
        raise DomainValidationError(f"{field_name} must be non-empty")
    if any(
        not isinstance(item, (int, float)) or isinstance(item, bool) for item in value
    ):
        raise DomainValidationError(f"{field_name} must contain only numeric values")

@dataclass(frozen=True, slots=True)
class SourceLocator:
    """Provider-neutral pointer to a live remote source (not a catalog id)."""

    provider: str
    locator: str

    def __post_init__(self) -> None:
        _require_text(self.provider, "provider")
        _require_text(self.locator, "locator")


@dataclass(frozen=True, slots=True)
class SourceReference:
    """Points back at the source a chunk or citation came from."""

    source_id: str
    source_type: str

    def __post_init__(self) -> None:
        _require_text(self.source_id, "source_id")
        _require_text(self.source_type, "source_type")


def _require_aware_datetime(value: datetime, name: str) -> None:
    """Reject non-datetime or naive datetime values for provenance fields."""
    if not isinstance(value, datetime):
        raise DomainValidationError(
            f"{name} must be a datetime, got {type(value).__name__}"
        )
    if value.tzinfo is None:
        raise DomainValidationError(f"{name} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class SourceMetadata:
    """Descriptive metadata about a source, carrying its provenance."""

    reference: SourceReference
    title: str | None = None
    provider: str | None = None
    content_format: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    extra: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.reference, SourceReference):
            raise DomainValidationError(
                f"reference must be a SourceReference, "
                f"got {type(self.reference).__name__}"
            )
        if self.created_at is not None:
            _require_aware_datetime(self.created_at, "created_at")
        if self.updated_at is not None:
            _require_aware_datetime(self.updated_at, "updated_at")

    @property
    def source_id(self) -> str:
        """The originating source identifier, preserved for traceability."""
        return self.reference.source_id


def _sha256_of_canonical_json(payload: object) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def fingerprint_text(text: str) -> str:
    """Return the SHA-256 of extracted text with line endings normalized to LF.

    Only line endings are normalized; any other whitespace change is a content
    change.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def chunk_content_sha256(content: str) -> str:
    """Return the SHA-256 of exact chunk text as UTF-8 bytes.

    Unlike ``fingerprint_text``, line endings are not normalized: embedding
    reuse keys must match the stored document bytes byte-for-byte.
    """
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def fingerprint_embedding_model(embedding_model: str) -> str:
    """Return the SHA-256 of an already-canonical embedding-model identity.

    ``ProcessingProfile.embedding_model`` is already canonical JSON; this hashes
    those UTF-8 bytes and must not JSON-serialize the string again.
    """
    return hashlib.sha256(embedding_model.encode("utf-8")).hexdigest()


def fingerprint_metadata(metadata: SourceMetadata) -> str:
    """Return the SHA-256 of the described source metadata.

    Covers title, provider, content format, and ``extra`` as canonical JSON.
    ``created_at`` and ``updated_at`` are excluded so restamping a document
    does not look like a metadata change.
    """
    return _sha256_of_canonical_json(
        {
            "title": metadata.title,
            "provider": metadata.provider,
            "content_format": metadata.content_format,
            "extra": dict(metadata.extra),
        }
    )


@dataclass(frozen=True, slots=True)
class ProcessingProfile:
    """Settings that determine how stored chunks were built.

    Documents indexed under a different profile fingerprint are re-ingested.
    """

    chunker_version: str
    chunk_size: int
    chunk_overlap: int
    embedding_model: str

    def __post_init__(self) -> None:
        _require_text(self.chunker_version, "chunker_version")
        _require_text(self.embedding_model, "embedding_model")
        _require_index(self.chunk_size, "chunk_size")
        _require_index(self.chunk_overlap, "chunk_overlap")
        if self.chunk_size == 0:
            raise DomainValidationError("chunk_size must be positive")

    @property
    def fingerprint(self) -> str:
        """SHA-256 of the canonical JSON of every profile field."""
        return _sha256_of_canonical_json(
            {
                "chunker_version": self.chunker_version,
                "chunk_size": self.chunk_size,
                "chunk_overlap": self.chunk_overlap,
                "embedding_model": self.embedding_model,
            }
        )


@dataclass(frozen=True, slots=True)
class SourceDocument:
    """A knowledge document available for retrieval.

    ``location_provenance`` is optional raw producer provenance or an accepted
    form (ADR 0020 D3 / #698). Create-time does **not** Protocol-check or call
    ``accept_location_provenance``; soft-reject happens at ingest only.
    """

    metadata: SourceMetadata
    content: str
    _: KW_ONLY
    location_provenance: object | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.metadata, SourceMetadata):
            raise DomainValidationError(
                f"metadata must be a SourceMetadata, "
                f"got {type(self.metadata).__name__}"
            )
        _require_text(self.content, "content")
        # Intentionally no provenance Protocol / accept checks here.

    @property
    def reference(self) -> SourceReference:
        """Provenance pointer for citing this document."""
        return self.metadata.reference

    @property
    def source_id(self) -> str:
        """The originating source identifier, preserved for traceability."""
        return self.metadata.source_id

@dataclass(frozen=True, slots=True)
class DocumentChunk:
    """A retrievable slice of a source document."""

    metadata: SourceMetadata
    index: int
    content: str

    def __post_init__(self) -> None:
        if not isinstance(self.metadata, SourceMetadata):
            raise DomainValidationError(
                f"metadata must be a SourceMetadata, "
                f"got {type(self.metadata).__name__}"
            )
        _require_index(self.index, "index")
        _require_text(self.content, "content")

    @property
    def reference(self) -> SourceReference:
        """Provenance pointer for citing this chunk."""
        return self.metadata.reference

    @property
    def source_id(self) -> str:
        """The originating source identifier, preserved for traceability."""
        return self.metadata.source_id


@dataclass(frozen=True, slots=True)
class ChunkPage:
    """One page of stored chunks plus whether more rows exist after this page.

    ``has_more`` is derived from the ordered id set before hydrate drops, so a
    skipped corrupt or vanished row cannot collapse pagination.
    """

    chunks: tuple[DocumentChunk, ...]
    has_more: bool

    def __post_init__(self) -> None:
        if not isinstance(self.chunks, tuple):
            raise DomainValidationError(
                f"chunks must be a tuple of DocumentChunk, "
                f"got {type(self.chunks).__name__}"
            )
        for index, chunk in enumerate(self.chunks):
            if not isinstance(chunk, DocumentChunk):
                raise DomainValidationError(
                    f"chunks[{index}] must be a DocumentChunk, "
                    f"got {type(chunk).__name__}"
                )
        if type(self.has_more) is not bool:
            raise DomainValidationError(
                f"has_more must be a bool, got {type(self.has_more).__name__}"
            )


type Vector = Sequence[float]


@dataclass(frozen=True, slots=True)
class EmbeddedChunk:
    """A chunk paired with its embedding, so the two cannot drift apart."""

    chunk: DocumentChunk
    vector: Vector
    embedding_profile: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.chunk, DocumentChunk):
            raise DomainValidationError(
                f"chunk must be a DocumentChunk, "
                f"got {type(self.chunk).__name__}"
            )
        _require_vector(self.vector, "vector")
        if self.embedding_profile is not None:
            _require_text(self.embedding_profile, "embedding_profile")

@dataclass(frozen=True, slots=True)
class ScoredChunk:
    """A retrieved chunk and how well it matched the query."""

    chunk: DocumentChunk
    score: float

    def __post_init__(self) -> None:
        if not isinstance(self.chunk, DocumentChunk):
            raise DomainValidationError(
                f"chunk must be a DocumentChunk, "
                f"got {type(self.chunk).__name__}"
            )
        if not isinstance(self.score, (int, float)) or isinstance(self.score, bool):
            raise DomainValidationError(
                f"score must be a finite number, "
                f"got {type(self.score).__name__}"
            )
        if not isfinite(self.score):
            raise DomainValidationError(
                f"score must be a finite number, got {self.score}"
            )


@dataclass(frozen=True, slots=True)
class ConnectorDocument:
    """A provider-neutral listing of one remote knowledge file.

    Args:
        reference (SourceReference): Stable identity used for ingest and catalog rows.
        file_name (str): Remote file name, including any suffix.
        revision (str): Provider revision marker used to skip unchanged files.
        extra (Mapping[str, str]): Opaque connector metadata (MIME type, size, flags).
        content_hash (str | None): Provider hash of the raw bytes (Drive
            ``md5Checksum``, GitHub blob SHA) when the provider declares one.
            A change detector only, never an identity.
        external_id (str | None): Provider-qualified immutable id when known.
        scope (str | None): Connection-level container for reconcile eligibility.
        locator (str | None): Mutable path, file name, or display key.
        renamed_from (str | None): Prior locator when the connector has reliable
            rename evidence.
    """

    reference: SourceReference
    file_name: str
    revision: str
    extra: Mapping[str, str] = field(default_factory=dict)
    content_hash: str | None = None
    external_id: str | None = None
    scope: str | None = None
    locator: str | None = None
    renamed_from: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reference, SourceReference):
            raise DomainValidationError(
                "reference must be a SourceReference"
            )
        _require_text(self.file_name, "file_name")
        _require_text(self.revision, "revision")
        if self.content_hash is not None:
            _require_text(self.content_hash, "content_hash")
        for name in ("external_id", "scope", "locator", "renamed_from"):
            value = getattr(self, name)
            if value is not None:
                _require_text(value, name)

    @property
    def source_id(self) -> str:
        """The originating source identifier, preserved for traceability."""
        return self.reference.source_id


@dataclass(frozen=True, slots=True)
class SourceIdentity:
    """Durable binding from a logical ``SourceReference`` to provider identity.

    ``source_id`` on ``reference`` is opaque and minted once. ``external_id``
    is the provider-qualified immutable id when the provider has one.
    ``first_seen_at`` is set on first bind and must be preserved across upserts.
    """

    reference: SourceReference
    connector_id: str
    scope: str
    external_id: str | None
    locator: str
    state: SourceIdentityState
    first_seen_at: datetime
    last_seen_at: datetime
    removed_at: datetime | None

    def __post_init__(self) -> None:
        if not isinstance(self.reference, SourceReference):
            raise DomainValidationError(
                f"reference must be a SourceReference, "
                f"got {type(self.reference).__name__}"
            )
        _require_text(self.connector_id, "connector_id")
        _require_text(self.scope, "scope")
        _require_text(self.locator, "locator")
        if self.external_id is not None:
            _require_text(self.external_id, "external_id")
        if self.state not in _SOURCE_IDENTITY_STATES:
            raise DomainValidationError("state must be 'active' or 'removed'")
        _require_aware_datetime(self.first_seen_at, "first_seen_at")
        _require_aware_datetime(self.last_seen_at, "last_seen_at")
        if self.last_seen_at < self.first_seen_at:
            raise DomainValidationError(
                "last_seen_at must be at or after first_seen_at"
            )
        if self.state == "active":
            if self.removed_at is not None:
                raise DomainValidationError(
                    "removed_at must be None when state is active"
                )
        elif self.removed_at is None:
            raise DomainValidationError(
                "removed_at is required when state is removed"
            )
        else:
            _require_aware_datetime(self.removed_at, "removed_at")


@dataclass(frozen=True, slots=True)
class UploadPayload:
    """Raw upload bytes and the client-supplied file name."""

    file_name: str
    content: bytes

    def __post_init__(self) -> None:
        _require_text(self.file_name, "file_name")
        if not isinstance(self.content, (bytes, bytearray)):
            raise DomainValidationError(
                f"content must be bytes, got {type(self.content).__name__}"
            )


@dataclass(frozen=True, slots=True)
class CatalogDocument:
    """Durable metadata for one catalogued knowledge document.

    The fingerprint fields are NULL when unknown (legacy rows, or rows that
    never reached READY). A NULL fingerprint never compares equal.
    """

    reference: SourceReference
    file_name: str
    title: str | None
    content_format: str | None
    status: CatalogStatus
    created_at: datetime
    updated_at: datetime
    chunk_count: int
    error: str | None
    revision: str | None = None
    connector_id: str | None = None
    content_fingerprint: str | None = None
    metadata_fingerprint: str | None = None
    processing_fingerprint: str | None = None
    provider_content_hash: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reference, SourceReference):
            raise DomainValidationError(
                f"reference must be a SourceReference, "
                f"got {type(self.reference).__name__}"
            )
        _require_text(self.file_name, "file_name")
        if not isinstance(self.status, CatalogStatus):
            raise DomainValidationError(
                f"status must be a CatalogStatus, "
                f"got {type(self.status).__name__}"
            )
        _require_aware_datetime(self.created_at, "created_at")
        _require_aware_datetime(self.updated_at, "updated_at")
        _require_index(self.chunk_count, "chunk_count")
        if self.revision is not None and not isinstance(self.revision, str):
            raise DomainValidationError(
                f"revision must be a string or None, "
                f"got {type(self.revision).__name__}"
            )
        if self.connector_id is not None:
            _require_text(self.connector_id, "connector_id")
        for name in (
            "content_fingerprint",
            "metadata_fingerprint",
            "processing_fingerprint",
            "provider_content_hash",
        ):
            value = getattr(self, name)
            if value is not None:
                _require_text(value, name)
