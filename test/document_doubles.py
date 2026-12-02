"""In-memory and controllable doubles for document-management tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ProcessingProfile,
    SourceDocument,
    SourceIdentity,
    SourceReference,
    SourceType,
    UploadPayload,
)

UPLOAD_PROFILE = ProcessingProfile(
    chunker_version="1",
    chunk_size=10,
    chunk_overlap=2,
    embedding_model="test-embedding",
)


def upload_profile() -> ProcessingProfile:
    """Processing-profile factory for ``ManageUploadedDocuments`` tests."""
    return UPLOAD_PROFILE


class InMemoryDocumentCatalog:
    """Dict-backed DocumentCatalog for application tests."""

    def __init__(self) -> None:
        self._records: dict[SourceReference, CatalogDocument] = {}
        self.fail_on_upsert: bool = False
        self.fail_on_delete: bool = False

    def all(self) -> Sequence[CatalogDocument]:
        return tuple(self._records.values())

    def get(self, reference: SourceReference) -> CatalogDocument | None:
        return self._records.get(reference)

    def upsert(self, document: CatalogDocument) -> None:
        if self.fail_on_upsert:
            raise RuntimeError("catalog upsert failed")
        self._records[document.reference] = document

    def delete(self, reference: SourceReference) -> None:
        if self.fail_on_delete:
            raise RuntimeError("catalog delete failed")
        self._records.pop(reference, None)

    def count(
        self,
        *,
        source_type: SourceType | None = None,
        status: CatalogStatus | None = None,
    ) -> int:
        total = 0
        for row in self._records.values():
            if source_type is not None and row.reference.source_type != source_type:
                continue
            if status is not None and row.status != status:
                continue
            total += 1
        return total

    def find_by_fingerprint(
        self,
        *,
        content_fingerprint: str | None = None,
        provider_content_hash: str | None = None,
    ) -> Sequence[CatalogDocument]:
        if (content_fingerprint is None) == (provider_content_hash is None):
            return ()
        matches: list[CatalogDocument] = []
        for row in self._records.values():
            if (
                content_fingerprint is not None
                and row.content_fingerprint == content_fingerprint
            ):
                matches.append(row)
            elif (
                provider_content_hash is not None
                and row.provider_content_hash == provider_content_hash
            ):
                matches.append(row)
        return tuple(matches)


class InMemorySourceIdentityStore:
    """Dict-backed SourceIdentityStore for application tests."""

    def __init__(self) -> None:
        self._records: dict[SourceReference, SourceIdentity] = {}
        self.fail_on_upsert: bool = False

    def for_connection(self, connector_id: str) -> Sequence[SourceIdentity]:
        return tuple(
            identity
            for identity in self._records.values()
            if identity.connector_id == connector_id
        )

    def upsert(self, identity: SourceIdentity) -> None:
        if self.fail_on_upsert:
            raise RuntimeError("identity upsert failed")
        if identity.external_id is not None:
            for existing in self._records.values():
                if (
                    existing.connector_id == identity.connector_id
                    and existing.external_id == identity.external_id
                    and existing.reference != identity.reference
                ):
                    raise RuntimeError(
                        "external_id is already bound to another source reference"
                    )
        previous = self._records.get(identity.reference)
        if previous is not None:
            identity = SourceIdentity(
                reference=identity.reference,
                connector_id=identity.connector_id,
                scope=identity.scope,
                external_id=identity.external_id,
                locator=identity.locator,
                state=identity.state,
                first_seen_at=previous.first_seen_at,
                last_seen_at=identity.last_seen_at,
                removed_at=identity.removed_at,
            )
        if identity.state == "active" and identity.external_id is None:
            for existing in self._records.values():
                if (
                    existing.reference != identity.reference
                    and existing.connector_id == identity.connector_id
                    and existing.scope == identity.scope
                    and existing.locator == identity.locator
                    and existing.state == "active"
                    and existing.external_id is None
                ):
                    raise RuntimeError("active locator already bound")
        self._records[identity.reference] = identity


class InMemoryUploadBlobStore:
    """Dict-backed UploadBlobStore for application tests."""

    def __init__(self) -> None:
        self._records: dict[SourceReference, UploadPayload] = {}
        self.fail_on_put: bool = False
        self.fail_on_delete: bool = False

    @property
    def records(self) -> dict[SourceReference, UploadPayload]:
        return self._records

    def put(self, reference: SourceReference, payload: UploadPayload) -> None:
        if self.fail_on_put:
            raise RuntimeError("blob put failed")
        self._records[reference] = payload

    def get(self, reference: SourceReference) -> UploadPayload | None:
        return self._records.get(reference)

    def delete(self, reference: SourceReference) -> None:
        if self.fail_on_delete:
            raise RuntimeError("blob delete failed")
        self._records.pop(reference, None)


class RecordingExtractor:
    """DocumentExtractor that returns a prepared document or raises."""

    def __init__(
        self,
        document_factory: Callable[[UploadPayload, SourceReference], SourceDocument]
        | None = None,
        *,
        error: BaseException | None = None,
    ) -> None:
        self._document_factory = document_factory
        self._error = error
        self.calls: list[tuple[UploadPayload, SourceReference]] = []

    def extract(
        self,
        payload: UploadPayload,
        *,
        reference: SourceReference,
    ) -> SourceDocument:
        self.calls.append((payload, reference))
        if self._error is not None:
            raise self._error
        if self._document_factory is None:
            raise AssertionError("no document factory configured")
        return self._document_factory(payload, reference)


class FixedIdFactory:
    """Deterministic source-id allocator for tests."""

    def __init__(self, *ids: str) -> None:
        self._ids = list(ids)
        self._index = 0

    def __call__(self) -> str:
        if self._index >= len(self._ids):
            raise AssertionError("FixedIdFactory exhausted")
        value = self._ids[self._index]
        self._index += 1
        return value


class FixedClock:
    """Deterministic timezone-aware clock for tests."""

    def __init__(self, *moments: datetime) -> None:
        if not moments:
            moments = (datetime(2026, 8, 28, 12, 0, tzinfo=UTC),)
        self._moments = list(moments)
        self._index = 0

    def __call__(self) -> datetime:
        if self._index >= len(self._moments):
            return self._moments[-1]
        value = self._moments[self._index]
        self._index += 1
        return value
