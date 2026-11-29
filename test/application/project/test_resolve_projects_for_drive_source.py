"""Resolve Drive documents to projects through reused #372 source associations."""

from __future__ import annotations

from datetime import UTC, datetime

from application.project.resolve import ResolveProjectsForSource
from domain.knowledge import SourceIdentity, SourceReference, SourceType
from domain.project.models import SourceScope
from infrastructure.connectors.google_drive.project_scope import (
    DRIVE_FILE_SCOPE_KIND,
    DRIVE_FOLDER_SCOPE_KIND,
    GoogleDriveSourceScopeResolver,
)
from test.application.project.project_fakes import InMemoryProjectStore, catalog_document, confirmed
from test.document_doubles import InMemoryDocumentCatalog, InMemorySourceIdentityStore

FOLDER_SCOPE = SourceScope("drive-conn-1", DRIVE_FOLDER_SCOPE_KIND, "folder-7")
FILE_SCOPE = SourceScope("drive-conn-1", DRIVE_FILE_SCOPE_KIND, "file-1")


def _identity() -> SourceIdentity:
    stamp = datetime(2026, 11, 29, tzinfo=UTC)
    return SourceIdentity(
        reference=SourceReference("file-1", SourceType.GOOGLE_DRIVE),
        connector_id="drive-conn-1",
        scope="gdrive:root:folder-7",
        external_id="gdrive:file:file-1",
        locator="guide.md",
        state="active",
        first_seen_at=stamp,
        last_seen_at=stamp,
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
