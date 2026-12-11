"""Synchronize connector documents into the catalog and vector store."""

from __future__ import annotations

import dataclasses
import enum
import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from application.artifact.sync import ArtifactSyncHook
from application.contracts import (
    ConnectorSyncOutcome,
    ConnectorSyncResponse,
    ConnectorSyncStatus,
    IngestRequest,
)
from application.errors import ApplicationValidationError
from application.ingest_knowledge import IngestFailure, IngestKnowledge
from application.observability import log_operation
from application.progress.reporting import report_stage
from application.relationship.transport import strip_transport_extra
from application.sync.identity import IdentityResolution, resolve_identities
from application.sync.vector_store_consistency import (
    PublishVerifyFailed,
    verify_workspace_publish,
)
from domain.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorUnavailableError,
    VectorStoreError,
)
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ConnectorDocument,
    ProcessingProfile,
    SourceDocument,
    SourceIdentity,
    SourceMetadata,
    SourceReference,
    fingerprint_metadata,
    fingerprint_text,
)
from domain.ports import (
    DocumentCatalog,
    KnowledgeConnector,
    MetadataDescribingConnector,
    SourceIdentityStore,
    VectorStore,
)

logger = logging.getLogger(__name__)


class _Fallback(enum.Enum):
    FETCH_AND_COMPARE = enum.auto()
    REINGEST = enum.auto()


class SyncConnectorDocuments:
    """List remote documents, skip unchanged READY rows, and ingest the rest.

    READY rows are compared by revision, processing profile, provider content
    hash, and content/metadata fingerprints (ADR 0012). A stored processing
    fingerprint that differs from ``processing_profile`` forces re-ingest; a
    NULL one is unknown and adopts the current profile after a skip or a
    successful re-ingest. When content is unchanged but metadata differs, chunk
    metadata is rewritten through ``vector_store_factory`` without re-embedding
    and the outcome is ``metadata_updated``; without a vector store factory
    such documents are re-ingested. A changed ``content_format`` also
    re-ingests, because chunk boundaries depend on it. Missing or inconsistent stored chunks fall
    back to re-ingest. Fingerprints are written only on READY rows.

    The ingest pipeline is built lazily once per run so a skip-only sync never
    constructs embedding credentials, while a multi-document run reuses one
    ingest instance.

    When ``reconcile_missing`` is enabled, catalog rows whose ``source_type`` is
    in ``reconcile_source_types`` and whose reference was not listed are hard-
    deleted (vectors first, then the catalog row) after a clean run. Incomplete
    listings must raise from the connector so reconcile never runs on a short
    list. Deletion is further narrowed by ``reconcile_connector_ids`` and/or
    ``reconcile_source_id_prefixes`` so a source type alone never deletes
    across connector instances. When ``reconcile_connector_ids`` is set,
    catalog rows with ``connector_id is None`` are treated as legacy
    pre-identity rows and claimed into that reconcile scope.

    If the run has any ``FAILED`` outcomes, same-scope rows are left alone
    (ingest failures must not look like remote deletes). Rows whose source-id
    scope (for example ``owner/repo:``) is outside every listed document are
    still removed so a repository change cannot leave the previous repo's
    documents behind.

    Args:
        connector (KnowledgeConnector): Remote listing and fetch adapter.
        catalog (DocumentCatalog): Durable document metadata store.
        ingest_factory (Callable[[], IngestKnowledge]): Builds the shared ingest
            pipeline on first use.
        now (Callable[[], datetime] | None): Clock for catalog timestamps.
            Defaults to timezone-aware UTC now.
        reconcile_missing (bool): When True, delete in-scope catalog rows that
            were not listed. Defaults to False (Drive semantics).
        reconcile_source_types (frozenset[str]): Source types eligible for
            reconcile. Empty by default; required non-empty when reconcile is on.
        reconcile_source_id_prefixes (frozenset[str]): When non-empty, only
            rows whose ``source_id`` starts with one of these prefixes are
            eligible for reconcile (narrower than source type alone).
        reconcile_connector_ids (frozenset[str]): When non-empty, only rows
            whose ``connector_id`` is in this set are eligible for reconcile.
        processing_profile (ProcessingProfile): Current chunking and embedding
            profile; its fingerprint is stored on READY rows.
        vector_store_factory (Callable[[], VectorStore] | None): Lazy vector
            store getter used for reconcile deletes and metadata-only updates.
            Required when ``reconcile_missing`` is True.
        identity_store (SourceIdentityStore | None): Durable identity map.
            Must be set together with ``connector_id`` and
            ``fully_listed_scopes`` (all-or-none).
        connector_id (str | None): Connection id for identity-aware sync.
        fully_listed_scopes (frozenset[str] | None): Trusted scopes fully
            listed this run; used for identity-scope reconcile.
    """

    def __init__(
        self,
        connector: KnowledgeConnector,
        catalog: DocumentCatalog,
        ingest_factory: Callable[[], IngestKnowledge],
        now: Callable[[], datetime] | None = None,
        *,
        processing_profile: ProcessingProfile,
        reconcile_missing: bool = False,
        reconcile_source_types: frozenset[str] = frozenset(),
        reconcile_source_id_prefixes: frozenset[str] | None = None,
        reconcile_connector_ids: frozenset[str] = frozenset(),
        vector_store_factory: Callable[[], VectorStore] | None = None,
        artifact_sync: ArtifactSyncHook | None = None,
        identity_store: SourceIdentityStore | None = None,
        connector_id: str | None = None,
        fully_listed_scopes: frozenset[str] | None = None,
    ) -> None:
        if reconcile_source_id_prefixes is None:
            reconcile_source_id_prefixes = frozenset()
        identity_fields = (identity_store, connector_id, fully_listed_scopes)
        identity_set = sum(field is not None for field in identity_fields)
        if identity_set not in (0, 3):
            raise ApplicationValidationError(
                "identity_store, connector_id, and fully_listed_scopes must "
                "be set together or all omitted"
            )
        if identity_store is not None:
            assert connector_id is not None and fully_listed_scopes is not None
            if not connector_id.strip():
                raise ApplicationValidationError("connector_id must be non-empty")
        if reconcile_missing and vector_store_factory is None:
            raise ApplicationValidationError(
                "vector_store_factory is required when reconcile_missing is True"
            )
        if reconcile_missing and not reconcile_source_types:
            raise ApplicationValidationError(
                "reconcile_source_types must be non-empty when reconcile_missing is True"
            )
        if reconcile_missing and identity_store is None and not (
            reconcile_source_id_prefixes or reconcile_connector_ids
        ):
            raise ApplicationValidationError(
                "reconcile_connector_ids or reconcile_source_id_prefixes must be "
                "non-empty when reconcile_missing is True"
            )
        self._connector = connector
        self._catalog = catalog
        self._ingest_factory = ingest_factory
        self._now = now or (lambda: datetime.now(UTC))
        self._shared_ingest: IngestKnowledge | None = None
        self._reconcile_missing = reconcile_missing
        self._reconcile_source_types = reconcile_source_types
        self._reconcile_source_id_prefixes = reconcile_source_id_prefixes
        self._reconcile_connector_ids = reconcile_connector_ids
        self._vector_store_factory = vector_store_factory
        self._artifact_sync = artifact_sync
        self._processing_fingerprint = processing_profile.fingerprint
        self._identity_store = identity_store
        self._connector_id = connector_id
        self._fully_listed_scopes = fully_listed_scopes

    def execute(self) -> ConnectorSyncResponse:
        """Synchronize listed connector documents in listing order.

        Returns:
            ConnectorSyncResponse: Per-document outcomes in listing order,
            followed by optional removals sorted by ``source_id``.

        Raises:
            Exception: Catalog writes, ingest-pipeline construction, connection-
                wide connector failures, unknown ingest errors, and reconcile
                adapter failures abort the remaining work.
        """
        # A re-run inside one operation (token refresh) restarts the counts.
        report_stage("listing", processed=0)
        documents = self._connector.list_documents()
        existing = {row.reference: row for row in self._catalog.all()}
        total = len(documents)
        report_stage("syncing_document", processed=0, total=total)
        if self._identity_store is None:
            outcomes: list[ConnectorSyncOutcome] = []
            for document in documents:
                outcomes.append(
                    self._sync_one(document, existing.get(document.reference))
                )
                report_stage("syncing_document", processed=len(outcomes), total=total)
        else:
            outcomes = self._sync_with_identities(documents, existing)
        if self._reconcile_missing:
            report_stage("reconciling")
        removals = self._reconcile(documents, existing, outcomes)
        self._drain_reconcile_pending()
        report_stage("finalizing")
        return ConnectorSyncResponse(outcomes=(*outcomes, *removals))

    def _sync_with_identities(
        self,
        documents: Sequence[ConnectorDocument],
        existing: dict[SourceReference, CatalogDocument],
    ) -> list[ConnectorSyncOutcome]:
        assert self._identity_store is not None
        assert self._connector_id is not None
        bound = self._identity_store.for_connection(self._connector_id)
        listed_types = {document.reference.source_type for document in documents}
        catalogued = tuple(
            reference
            for reference, row in existing.items()
            if row.connector_id == self._connector_id
            or (
                row.connector_id is None
                and reference.source_type in listed_types
            )
        )
        resolutions = resolve_identities(documents, bound, catalogued)
        bound_by_ref = {identity.reference: identity for identity in bound}
        outcomes: list[ConnectorSyncOutcome] = []
        for document, resolution in zip(documents, resolutions, strict=True):
            outcomes.append(
                self._sync_resolved(
                    document, resolution, existing, bound_by_ref
                )
            )
            report_stage(
                "syncing_document", processed=len(outcomes), total=len(documents)
            )
        return outcomes

    def _sync_resolved(
        self,
        document: ConnectorDocument,
        resolution: IdentityResolution,
        existing: dict[SourceReference, CatalogDocument],
        bound_by_ref: dict[SourceReference, SourceIdentity],
    ) -> ConnectorSyncOutcome:
        assert self._identity_store is not None
        assert self._connector_id is not None
        if resolution.error is not None or resolution.logical_reference is None:
            return ConnectorSyncOutcome(
                source_id=document.source_id,
                status=ConnectorSyncStatus.FAILED,
                chunk_count=0,
                chunks_embedded=0,
                chunks_reused=0,
                error_type="IdentityResolutionError",
            )
        logical = resolution.logical_reference
        previous_ref = resolution.previous_reference
        previous_identity = (
            bound_by_ref.get(previous_ref)
            if previous_ref is not None
            else bound_by_ref.get(logical)
        )
        logical_document = dataclasses.replace(document, reference=logical)
        was_removed = (
            previous_identity is not None and previous_identity.state == "removed"
        ) or resolution.restored
        # Sync the new key first. Retire the reminted key only after success so
        # a transient failure does not delete searchable content or unbind
        # external_id (which would mint a fresh identity on the next run).
        outcome = self._sync_one(logical_document, existing.get(logical))
        if outcome.status is ConnectorSyncStatus.FAILED:
            return dataclasses.replace(
                outcome,
                previous_locator=resolution.previous_locator,
            )
        if previous_ref is not None and previous_ref != logical:
            self._retire_reminted_identity(
                previous_ref,
                previous_identity=previous_identity,
                existing=existing,
            )
        identity = self._bind_identity(
            logical_document,
            previous=previous_identity,
        )
        status = outcome.status
        if (
            was_removed
            and identity.state == "active"
            and identity.removed_at is None
            and status
            is not ConnectorSyncStatus.FAILED
        ):
            status = ConnectorSyncStatus.RESTORED
        return dataclasses.replace(
            outcome,
            status=status,
            previous_locator=resolution.previous_locator,
        )

    def _retire_reminted_identity(
        self,
        previous_ref: SourceReference,
        *,
        previous_identity: SourceIdentity | None,
        existing: dict[SourceReference, CatalogDocument],
    ) -> None:
        """Drop catalog/vectors for a reminted key and release its external_id."""
        assert self._identity_store is not None
        row = existing.get(previous_ref)
        if row is not None:
            if self._vector_store_factory is not None:
                self._vector_store_factory().delete_source(row.reference)
            self._catalog.delete(row.reference)
            if self._artifact_sync is not None:
                self._artifact_sync.on_removed(row.reference)
            existing.pop(previous_ref, None)
        if previous_identity is None:
            return
        now = self._now()
        self._identity_store.upsert(
            SourceIdentity(
                reference=previous_identity.reference,
                connector_id=previous_identity.connector_id,
                scope=previous_identity.scope,
                external_id=None,
                locator=previous_identity.locator,
                state="removed",
                first_seen_at=previous_identity.first_seen_at,
                last_seen_at=now,
                removed_at=now,
            )
        )

    def _bind_identity(
        self,
        document: ConnectorDocument,
        *,
        previous: SourceIdentity | None,
    ) -> SourceIdentity:
        assert self._identity_store is not None
        assert self._connector_id is not None
        now = self._now()
        scope = document.scope
        locator = document.locator or document.file_name
        if scope is None:
            raise ApplicationValidationError(
                "listed documents require scope when identity sync is enabled"
            )
        identity = SourceIdentity(
            reference=document.reference,
            connector_id=self._connector_id,
            scope=scope,
            external_id=document.external_id,
            locator=locator,
            state="active",
            first_seen_at=previous.first_seen_at if previous is not None else now,
            last_seen_at=now,
            removed_at=None,
        )
        self._identity_store.upsert(identity)
        return identity

    def _ingest(self) -> IngestKnowledge:
        if self._shared_ingest is None:
            self._shared_ingest = self._ingest_factory()
        return self._shared_ingest

    def _sync_one(
        self,
        document: ConnectorDocument,
        previous: CatalogDocument | None,
    ) -> ConnectorSyncOutcome:
        ready = (
            previous
            if previous is not None and previous.status is CatalogStatus.READY
            else None
        )
        current_profile = (
            ready is not None
            and ready.processing_fingerprint == self._processing_fingerprint
        )
        if ready is not None and (
            current_profile or ready.processing_fingerprint is None
        ):
            if ready.revision == document.revision:
                return self._skip(document, ready)
        fallback = _Fallback.FETCH_AND_COMPARE
        if ready is not None and current_profile:
            shortcut = self._try_provider_hash(document, ready)
            if isinstance(shortcut, ConnectorSyncOutcome):
                return shortcut
            fallback = shortcut
        fetched = self._fetch(document, previous)
        if isinstance(fetched, ConnectorSyncOutcome):
            return fetched
        content_fingerprint = fingerprint_text(fetched.content)
        if (
            fallback is _Fallback.FETCH_AND_COMPARE
            and ready is not None
            and current_profile
            and ready.content_fingerprint == content_fingerprint
            and ready.content_format == fetched.metadata.content_format
        ):
            applied = self._apply_metadata(
                document, ready, fetched.metadata, content_fingerprint
            )
            if isinstance(applied, ConnectorSyncOutcome):
                return applied
        return self._ingest_source(document, previous, fetched)

    def _skip(
        self, document: ConnectorDocument, previous: CatalogDocument
    ) -> ConnectorSyncOutcome:
        stamped = _connector_id_of(document)
        adopted = previous.processing_fingerprint is None
        if adopted or (stamped and previous.connector_id != stamped):
            self._catalog.upsert(
                dataclasses.replace(
                    previous,
                    connector_id=stamped or previous.connector_id,
                    processing_fingerprint=self._processing_fingerprint,
                )
            )
        if adopted:
            log_operation(
                logger,
                operation="connector_sync",
                outcome="processing_profile_adopted",
                source_id=document.source_id,
                source_type=document.reference.source_type,
            )
        if self._artifact_sync is not None:
            backfill = self._backfill_missing_descriptor(document, previous)
            if isinstance(backfill, ConnectorSyncOutcome):
                return backfill
            if not backfill:
                self._artifact_sync.on_skipped(document.reference)
            self._retry_relationship_record(document, previous)
        return ConnectorSyncOutcome(
            source_id=document.source_id,
            status=ConnectorSyncStatus.SKIPPED,
            chunk_count=previous.chunk_count,
            chunks_embedded=0,
            chunks_reused=0,
        )

    def _backfill_missing_descriptor(
        self,
        document: ConnectorDocument,
        previous: CatalogDocument,
    ) -> ConnectorSyncOutcome | bool:
        """Fetch and describe when a READY skip has no artifact descriptor yet.

        Returns ``True`` when a descriptor was written, ``False`` when none was
        needed / could be written without failing the sync, or a failed outcome.
        """
        assert self._artifact_sync is not None
        if self._artifact_sync.has_descriptor(document.reference):
            return False
        fetched = self._fetch(document, previous)
        if isinstance(fetched, ConnectorSyncOutcome):
            return fetched
        try:
            self._artifact_sync.on_ready(fetched, revision=document.revision)
        except Exception as error:
            return _failed_outcome(document, error)
        return True

    def _retry_relationship_record(
        self,
        document: ConnectorDocument,
        previous: CatalogDocument,
    ) -> None:
        """Fetch and retry relationship recording when a prior attempt failed."""
        assert self._artifact_sync is not None
        needs = getattr(self._artifact_sync, "needs_relationship_retry", None)
        retry = getattr(self._artifact_sync, "record_relationships_if_needed", None)
        if not callable(needs) or not callable(retry):
            return
        links_fingerprint = document.extra.get("kernector.links_fingerprint.v1")
        try:
            should_retry = needs(
                document.reference,
                revision=document.revision,
                links_fingerprint=links_fingerprint,
            )
        except Exception as error:
            # Relationship lookups are best-effort after ingest; a failure on
            # one skipped issue must not abort the rest of the sync.
            log_operation(
                logger,
                operation="relationship_retry_check",
                outcome="error",
                level=logging.ERROR,
                error_type=type(error).__name__,
                source_id=document.source_id,
                source_type=document.reference.source_type,
            )
            return
        if not should_retry:
            return
        fetched = self._fetch(document, previous)
        if isinstance(fetched, ConnectorSyncOutcome):
            return
        retry(fetched, revision=document.revision)

    def _try_provider_hash(
        self, document: ConnectorDocument, previous: CatalogDocument
    ) -> ConnectorSyncOutcome | _Fallback:
        """Describe metadata without fetching when both provider hashes match.

        A described ``content_format`` that differs from the row's falls back
        to fetching, because chunk boundaries depend on it.
        """
        if (
            document.content_hash is None
            or previous.provider_content_hash != document.content_hash
            or previous.content_fingerprint is None
            or self._vector_store_factory is None
            or not isinstance(self._connector, MetadataDescribingConnector)
        ):
            return _Fallback.FETCH_AND_COMPARE
        try:
            page = self._vector_store_factory().list_source_chunks(
                previous.reference, limit=1
            )
        except VectorStoreError as error:
            return _failed_outcome(document, error)
        if not page.chunks:
            _log_vector_recovery(document, "vector_chunks_missing")
            return _Fallback.REINGEST
        try:
            metadata = self._connector.describe_document(
                document, page.chunks[0].metadata
            )
        except (ConnectorAuthError, ConnectorUnavailableError):
            raise
        except ConnectorError:
            return _Fallback.FETCH_AND_COMPARE
        if metadata.content_format != previous.content_format:
            return _Fallback.FETCH_AND_COMPARE
        return self._apply_metadata(
            document, previous, metadata, previous.content_fingerprint
        )

    def _apply_metadata(
        self,
        document: ConnectorDocument,
        previous: CatalogDocument,
        metadata: SourceMetadata,
        content_fingerprint: str,
    ) -> ConnectorSyncOutcome | _Fallback:
        """Advance an unchanged-content row, rewriting chunk metadata if needed.

        The catalog is only written after the vector store reports exactly the
        row's chunk count, so a failed or partial rewrite is retried next run.
        """
        ingest_metadata = _metadata_without_transport_keys(metadata)
        metadata_fingerprint = fingerprint_metadata(ingest_metadata)
        updated_at = self._now()
        if previous.metadata_fingerprint != metadata_fingerprint:
            if self._vector_store_factory is None:
                return _Fallback.REINGEST
            stamped = dataclasses.replace(
                ingest_metadata,
                created_at=previous.created_at,
                updated_at=updated_at,
            )
            try:
                count = self._vector_store_factory().update_source_metadata(
                    previous.reference, stamped
                )
            except VectorStoreError as error:
                return _failed_outcome(document, error)
            if count == 0 or count != previous.chunk_count:
                _log_vector_recovery(document, "vector_chunks_inconsistent")
                return _Fallback.REINGEST
        self._catalog.upsert(
            dataclasses.replace(
                previous,
                file_name=document.file_name,
                title=metadata.title,
                content_format=metadata.content_format,
                status=CatalogStatus.READY,
                updated_at=updated_at,
                error=None,
                revision=document.revision,
                connector_id=_connector_id_of(document),
                content_fingerprint=content_fingerprint,
                metadata_fingerprint=metadata_fingerprint,
                processing_fingerprint=self._processing_fingerprint,
                provider_content_hash=document.content_hash,
            )
        )
        if self._artifact_sync is not None:
            try:
                on_meta = getattr(self._artifact_sync, "on_metadata_updated", None)
                if callable(on_meta):
                    # Metadata stub: descriptor + provider Record; Match skipped.
                    on_meta(
                        SourceDocument(metadata, "."),
                        revision=document.revision,
                    )
            except Exception as error:
                return _failed_outcome(document, error)
        return ConnectorSyncOutcome(
            source_id=document.source_id,
            status=ConnectorSyncStatus.METADATA_UPDATED,
            chunk_count=previous.chunk_count,
            chunks_embedded=0,
            chunks_reused=0,
        )

    def _fetch(
        self,
        document: ConnectorDocument,
        previous: CatalogDocument | None,
    ) -> SourceDocument | ConnectorSyncOutcome:
        try:
            return self._connector.fetch_document(document)
        except (ConnectorAuthError, ConnectorUnavailableError):
            raise
        except ConnectorError as error:
            if previous is None:
                now = self._now()
                self._catalog.upsert(
                    _failed_row(
                        document,
                        created_at=now,
                        updated_at=now,
                        error=error,
                    )
                )
            return _failed_outcome(document, error)

    def _ingest_source(
        self,
        document: ConnectorDocument,
        previous: CatalogDocument | None,
        source: SourceDocument,
    ) -> ConnectorSyncOutcome:
        ingest = self._ingest()
        updated_at = self._now()
        created_at = previous.created_at if previous is not None else updated_at
        source = dataclasses.replace(
            source,
            metadata=dataclasses.replace(
                source.metadata,
                created_at=created_at,
                updated_at=updated_at,
            ),
        )
        ingest_source = _without_transport_keys(source)
        pending = _pending_row(
            document,
            ingest_source,
            previous,
            created_at=created_at,
            updated_at=updated_at,
        )
        self._catalog.upsert(pending)
        try:
            response = ingest.execute(IngestRequest(documents=(ingest_source,)))
        except IngestFailure as error:
            self._recover_ingest_failure(previous, pending, error)
            return _failed_outcome(document, error)
        except ApplicationValidationError as error:
            self._recover_pre_mutation(previous, pending, error)
            return _failed_outcome(document, error)
        except Exception as error:
            self._write_status(pending, CatalogStatus.DEGRADED, error)
            _log_document_failure(document, error)
            raise
        # Test doubles that never write vectors set publishes_vectors=False so
        # sync flows can keep an injected store without failing publish verify.
        if self._vector_store_factory is not None and getattr(
            ingest, "publishes_vectors", True
        ):
            try:
                verify_workspace_publish(
                    self._vector_store_factory(),
                    pending.reference,
                    expected_chunk_count=response.chunk_count,
                )
            except PublishVerifyFailed as error:
                self._write_status(pending, CatalogStatus.DEGRADED, error)
                return _failed_outcome(document, error)
        ready = dataclasses.replace(
            pending,
            status=CatalogStatus.READY,
            chunk_count=response.chunk_count,
            content_fingerprint=fingerprint_text(ingest_source.content),
            metadata_fingerprint=fingerprint_metadata(ingest_source.metadata),
            processing_fingerprint=self._processing_fingerprint,
            provider_content_hash=document.content_hash,
        )
        self._catalog.upsert(ready)
        if self._artifact_sync is not None:
            try:
                self._artifact_sync.on_ready(source, revision=document.revision)
            except Exception as error:
                self._write_status(ready, CatalogStatus.FAILED, error)
                return _failed_outcome(document, error)
        status = (
            ConnectorSyncStatus.UPDATED
            if previous is not None and previous.status is CatalogStatus.READY
            else ConnectorSyncStatus.INGESTED
        )
        return ConnectorSyncOutcome(
            source_id=document.source_id,
            status=status,
            chunk_count=response.chunk_count,
            chunks_embedded=response.chunks_embedded,
            chunks_reused=response.chunks_reused,
        )

    def _drain_reconcile_pending(self) -> None:
        """Replay durable PENDING relationship reconcile checkpoints (#376)."""
        if self._artifact_sync is None:
            return
        drain = getattr(self._artifact_sync, "drain_pending", None)
        if callable(drain):
            drain()

    def _reconcile(
        self,
        documents: Sequence[ConnectorDocument],
        existing: dict[SourceReference, CatalogDocument],
        outcomes: Sequence[ConnectorSyncOutcome],
    ) -> tuple[ConnectorSyncOutcome, ...]:
        if not self._reconcile_missing:
            return ()
        has_failures = any(
            outcome.status is ConnectorSyncStatus.FAILED for outcome in outcomes
        )
        if has_failures and not documents:
            return ()
        if self._identity_store is not None:
            return self._reconcile_by_identity(
                documents, existing, outcomes, has_failures
            )
        listed = {document.reference for document in documents}
        listed_scopes = {
            scope
            for document in documents
            if (scope := _source_id_scope(document.source_id)) is not None
        }
        prefixes = self._reconcile_source_id_prefixes
        connector_ids = self._reconcile_connector_ids
        missing = sorted(
            (
                row
                for reference, row in existing.items()
                if reference.source_type in self._reconcile_source_types
                and reference not in listed
                and (
                    not prefixes
                    or any(
                        reference.source_id.startswith(prefix)
                        for prefix in prefixes
                    )
                )
                and _row_in_connector_scope(row, connector_ids)
                and (
                    not has_failures
                    or _source_id_scope(reference.source_id) not in listed_scopes
                )
            ),
            key=lambda row: row.reference.source_id,
        )
        if not missing:
            return ()
        assert self._vector_store_factory is not None
        store = self._vector_store_factory()
        removals: list[ConnectorSyncOutcome] = []
        for row in missing:
            store.delete_source(row.reference)
            self._catalog.delete(row.reference)
            if self._artifact_sync is not None:
                self._artifact_sync.on_removed(row.reference)
            removals.append(
                ConnectorSyncOutcome(
                    source_id=row.reference.source_id,
                    status=ConnectorSyncStatus.REMOVED,
                    chunk_count=0,
                    chunks_embedded=0,
                    chunks_reused=0,
                )
            )
        return tuple(removals)

    def _reconcile_by_identity(
        self,
        documents: Sequence[ConnectorDocument],
        existing: dict[SourceReference, CatalogDocument],
        outcomes: Sequence[ConnectorSyncOutcome],
        has_failures: bool,
    ) -> tuple[ConnectorSyncOutcome, ...]:
        assert self._identity_store is not None
        assert self._connector_id is not None
        assert self._fully_listed_scopes is not None
        assert self._vector_store_factory is not None
        bound = list(self._identity_store.for_connection(self._connector_id))
        by_source_id = {
            identity.reference.source_id: identity for identity in bound
        }
        seen_ids = {outcome.source_id for outcome in outcomes}
        listed_external_ids = {
            document.external_id
            for document in documents
            if document.external_id is not None
        }
        failed_scopes: set[str] = set()
        if has_failures:
            for outcome in outcomes:
                if outcome.status is not ConnectorSyncStatus.FAILED:
                    continue
                identity = by_source_id.get(outcome.source_id)
                if identity is not None:
                    failed_scopes.add(identity.scope)
        store = self._vector_store_factory()
        removals: list[ConnectorSyncOutcome] = []
        now = self._now()
        tombstoned: set[SourceReference] = set()
        for identity in sorted(bound, key=lambda item: item.reference.source_id):
            if identity.state != "active":
                continue
            if identity.reference.source_type not in self._reconcile_source_types:
                continue
            scope_selected = identity.scope in self._fully_listed_scopes
            # Scopes outside fully_listed_scopes are deselected (Drive folder
            # drops, Jira project deselect). Tombstone them; do not leave
            # bound catalog rows searchable indefinitely.
            if scope_selected and identity.reference.source_id in seen_ids:
                continue
            if scope_selected and has_failures and identity.scope in failed_scopes:
                continue
            if not scope_selected and identity.reference.source_id in seen_ids:
                # Listed under a different scope this run; remint handles it.
                continue
            if (
                identity.external_id is not None
                and identity.external_id in listed_external_ids
            ):
                # Listed this run under any scope (including remint between two
                # selected projects). Keep the old binding until a successful
                # remint retires it — a failed remint must not look like a delete.
                continue
            row = existing.get(identity.reference)
            deleted_row = False
            if row is not None:
                store.delete_source(row.reference)
                self._catalog.delete(row.reference)
                if self._artifact_sync is not None:
                    self._artifact_sync.on_removed(row.reference)
                deleted_row = True
            self._identity_store.upsert(
                SourceIdentity(
                    reference=identity.reference,
                    connector_id=identity.connector_id,
                    scope=identity.scope,
                    external_id=identity.external_id,
                    locator=identity.locator,
                    state="removed",
                    first_seen_at=identity.first_seen_at,
                    last_seen_at=now,
                    removed_at=now,
                )
            )
            tombstoned.add(identity.reference)
            # Selection may already have purged the catalog row; only count a
            # REMOVED outcome when this sync actually deleted one.
            if deleted_row:
                removals.append(
                    ConnectorSyncOutcome(
                        source_id=identity.reference.source_id,
                        status=ConnectorSyncStatus.REMOVED,
                        chunk_count=0,
                        chunks_embedded=0,
                        chunks_reused=0,
                    )
                )
        if not has_failures:
            bound_refs = {identity.reference for identity in bound}
            connector_ids = frozenset({self._connector_id})
            prefixes = self._reconcile_source_id_prefixes
            legacy = sorted(
                (
                    row
                    for reference, row in existing.items()
                    if reference.source_type in self._reconcile_source_types
                    and reference.source_id not in seen_ids
                    and reference not in tombstoned
                    and reference not in bound_refs
                    and _row_in_connector_scope(row, connector_ids)
                    and (
                        not prefixes
                        or any(
                            reference.source_id.startswith(prefix)
                            for prefix in prefixes
                        )
                    )
                ),
                key=lambda row: row.reference.source_id,
            )
            for row in legacy:
                store.delete_source(row.reference)
                self._catalog.delete(row.reference)
                if self._artifact_sync is not None:
                    self._artifact_sync.on_removed(row.reference)
                removals.append(
                    ConnectorSyncOutcome(
                        source_id=row.reference.source_id,
                        status=ConnectorSyncStatus.REMOVED,
                        chunk_count=0,
                        chunks_embedded=0,
                        chunks_reused=0,
                    )
                )
        return tuple(removals)

    def _recover_ingest_failure(
        self,
        previous: CatalogDocument | None,
        pending: CatalogDocument,
        error: IngestFailure,
    ) -> None:
        if not error.vector_mutation_started:
            self._recover_pre_mutation(previous, pending, error)
            return
        self._write_status(pending, CatalogStatus.DEGRADED, error)

    def _recover_pre_mutation(
        self,
        previous: CatalogDocument | None,
        pending: CatalogDocument,
        error: BaseException,
    ) -> None:
        if previous is not None:
            self._catalog.upsert(previous)
            return
        self._write_status(pending, CatalogStatus.FAILED, error)

    def _write_status(
        self,
        pending: CatalogDocument,
        status: CatalogStatus,
        error: BaseException,
    ) -> None:
        self._catalog.upsert(
            dataclasses.replace(
                pending,
                status=status,
                error=type(error).__name__,
            )
        )


def _connector_id_of(document: ConnectorDocument) -> str | None:
    value = document.extra.get("connector_id")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _metadata_without_transport_keys(metadata: SourceMetadata) -> SourceMetadata:
    return dataclasses.replace(
        metadata, extra=strip_transport_extra(metadata.extra)
    )


def _without_transport_keys(source: SourceDocument) -> SourceDocument:
    return dataclasses.replace(
        source, metadata=_metadata_without_transport_keys(source.metadata)
    )


def _row_in_connector_scope(
    row: CatalogDocument, connector_ids: frozenset[str]
) -> bool:
    """Return whether ``row`` is eligible for connector-scoped reconcile.

    Rows with a matching ``connector_id`` are always in scope. Rows with
    ``connector_id is None`` are treated as legacy pre-identity catalog
    entries and claimed by the active connector reconcile so a repository
    change can still remove them.
    """
    if not connector_ids:
        return True
    if row.connector_id is None:
        return True
    return row.connector_id in connector_ids


def _source_id_scope(source_id: str) -> str | None:
    """Return the stable scope prefix for a connector source id.

    GitHub repo files use ``owner/repo:path``; Project issues use ``issue:…``.
    Scope is the segment through the first ``:`` so a repository change can
    drop the previous repo even when the current sync has ingest failures.
    """
    if not source_id or ":" not in source_id:
        return None
    return source_id.split(":", 1)[0] + ":"


def _failed_row(
    document: ConnectorDocument,
    *,
    created_at: datetime,
    updated_at: datetime,
    error: BaseException,
) -> CatalogDocument:
    return CatalogDocument(
        reference=document.reference,
        file_name=document.file_name,
        title=None,
        content_format=None,
        status=CatalogStatus.FAILED,
        created_at=created_at,
        updated_at=updated_at,
        chunk_count=0,
        error=type(error).__name__,
        revision=document.revision,
        connector_id=_connector_id_of(document),
    )


def _pending_row(
    document: ConnectorDocument,
    source: SourceDocument,
    previous: CatalogDocument | None,
    *,
    created_at: datetime,
    updated_at: datetime,
) -> CatalogDocument:
    """Build the PENDING row; fingerprints stay at the previous row's values."""
    return CatalogDocument(
        reference=document.reference,
        file_name=document.file_name,
        title=source.metadata.title,
        content_format=source.metadata.content_format,
        status=CatalogStatus.PENDING,
        created_at=created_at,
        updated_at=updated_at,
        chunk_count=0,
        error=None,
        revision=document.revision,
        connector_id=_connector_id_of(document),
        content_fingerprint=previous.content_fingerprint if previous else None,
        metadata_fingerprint=previous.metadata_fingerprint if previous else None,
        processing_fingerprint=(
            previous.processing_fingerprint if previous else None
        ),
        provider_content_hash=(
            previous.provider_content_hash if previous else None
        ),
    )


def _failed_outcome(
    document: ConnectorDocument, error: BaseException
) -> ConnectorSyncOutcome:
    _log_document_failure(document, error)
    return ConnectorSyncOutcome(
        source_id=document.source_id,
        status=ConnectorSyncStatus.FAILED,
        chunk_count=0,
        chunks_embedded=0,
        chunks_reused=0,
        error_type=type(error).__name__,
    )


def _log_vector_recovery(document: ConnectorDocument, outcome: str) -> None:
    log_operation(
        logger,
        operation="connector_sync",
        outcome=outcome,
        level=logging.WARNING,
        source_id=document.source_id,
        source_type=document.reference.source_type,
    )


def _log_document_failure(
    document: ConnectorDocument, error: BaseException
) -> None:
    log_operation(
        logger,
        operation="connector_sync",
        outcome="error",
        level=logging.ERROR,
        error_type=type(error).__name__,
        source_id=document.source_id,
        source_type=document.reference.source_type,
    )
