"""Resolve Drive documents to projects through reused #372 source associations."""

from __future__ import annotations

from datetime import UTC, datetime

from application.contracts import IngestRequest, IngestResponse
from application.project.resolve import ResolveProjectsForSource
from application.sync_connector import SyncConnectorDocuments
from domain.knowledge import (
    ConnectorDocument,
    ProcessingProfile,
    SourceDocument,
    SourceIdentity,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from domain.project.models import SourceScope
from infrastructure.config import GoogleDriveSettings
from infrastructure.connectors.google_drive.connector import GoogleDriveConnector
from infrastructure.connectors.google_drive.project_scope import (
    DRIVE_FILE_SCOPE_KIND,
    DRIVE_FOLDER_SCOPE_KIND,
    GoogleDriveSourceScopeResolver,
)
from test.application.project.project_fakes import InMemoryProjectStore, catalog_document, confirmed
from test.document_doubles import (
    FixedClock,
    InMemoryDocumentCatalog,
    InMemorySourceIdentityStore,
)
from test.infrastructure.connectors.google_drive.test_connector import FakeDriveFiles, _file

FOLDER_SCOPE = SourceScope("drive-conn-1", DRIVE_FOLDER_SCOPE_KIND, "folder-7")
FILE_SCOPE = SourceScope("drive-conn-1", DRIVE_FILE_SCOPE_KIND, "file-1")
NOW = datetime(2026, 11, 29, tzinfo=UTC)
PROFILE = ProcessingProfile(
    chunker_version="1",
    chunk_size=10,
    chunk_overlap=2,
    embedding_model="test-embedding",
)


class _RecordingIngest:
    def __init__(self, *, chunk_count: int = 1) -> None:
        self.chunk_count = chunk_count

    def execute(self, request: IngestRequest) -> IngestResponse:
        return IngestResponse(
            accepted_ids=[document.source_id for document in request.documents],
            chunk_count=self.chunk_count,
            chunks_embedded=self.chunk_count,
            chunks_reused=0,
        )


def _identity() -> SourceIdentity:
    return SourceIdentity(
        reference=SourceReference("file-1", SourceType.GOOGLE_DRIVE),
        connector_id="drive-conn-1",
        scope="gdrive:root:folder-7",
        external_id="gdrive:file:file-1",
        locator="guide.md",
        state="active",
        first_seen_at=NOW,
        last_seen_at=NOW,
        removed_at=None,
    )


def test_drive_document_resolves_through_folder_and_exact_file_scopes() -> None:
    store = InMemoryProjectStore()
    with store.transaction() as tx:
        tx.associations.add(confirmed("prj_folder", FOLDER_SCOPE))
        tx.associations.add(confirmed("prj_file", FILE_SCOPE))

    identities = InMemorySourceIdentityStore()
    identities.upsert(_identity())
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(catalog_document("file-1", "google_drive", "drive-conn-1"))
    resolve = ResolveProjectsForSource(
        store=store,
        catalog=catalog,
        resolvers={
            "google_drive": GoogleDriveSourceScopeResolver(identity_store=identities)
        },
    )

    assert resolve.execute(SourceReference("file-1", SourceType.GOOGLE_DRIVE)) == (
        "prj_file",
        "prj_folder",
    )


def test_sync_stamps_connector_id_so_drive_documents_resolve_to_projects() -> None:
    files = FakeDriveFiles(
        [
            {
                "files": [
                    _file(
                        "file-1",
                        "guide.md",
                        parents=["folder-7"],
                    )
                ]
            }
        ]
    )
    connector = GoogleDriveConnector(
        GoogleDriveSettings(
            service_account_file=None,
            folder_id="folder-7",
            page_size=100,
        ),
        max_upload_bytes=1024,
        files=files,
        folder_ids=("folder-7",),
        connector_id="drive-conn-1",
    )
    listed = tuple(connector.list_documents())
    assert len(listed) == 1
    assert listed[0].extra["connector_id"] == "drive-conn-1"

    catalog = InMemoryDocumentCatalog()
    identities = InMemorySourceIdentityStore()
    source = SourceDocument(
        SourceMetadata(
            listed[0].reference,
            title="guide",
            provider="google_drive",
            content_format="markdown",
            extra={"file_name": listed[0].file_name},
        ),
        "guide body",
    )

    class _ListingConnector:
        def list_documents(self) -> tuple[ConnectorDocument, ...]:
            return listed

        def fetch_document(self, document: ConnectorDocument) -> SourceDocument:
            assert document.source_id == listed[0].source_id
            return source

    SyncConnectorDocuments(
        connector=_ListingConnector(),
        catalog=catalog,
        ingest_factory=lambda: _RecordingIngest(chunk_count=1),
        now=FixedClock(NOW),
        processing_profile=PROFILE,
        identity_store=identities,
        connector_id="drive-conn-1",
        fully_listed_scopes=frozenset({"gdrive:root:folder-7"}),
    ).execute()

    row = catalog.get(SourceReference("file-1", SourceType.GOOGLE_DRIVE))
    assert row is not None
    assert row.connector_id == "drive-conn-1"

    store = InMemoryProjectStore()
    with store.transaction() as tx:
        tx.associations.add(confirmed("prj_folder", FOLDER_SCOPE))
        tx.associations.add(confirmed("prj_file", FILE_SCOPE))

    resolve = ResolveProjectsForSource(
        store=store,
        catalog=catalog,
        resolvers={
            "google_drive": GoogleDriveSourceScopeResolver(identity_store=identities)
        },
    )
    assert resolve.execute(SourceReference("file-1", SourceType.GOOGLE_DRIVE)) == (
        "prj_file",
        "prj_folder",
    )
