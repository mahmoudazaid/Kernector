from __future__ import annotations

from datetime import UTC, datetime

from domain.knowledge import SourceIdentity, SourceReference, SourceType
from infrastructure.connectors.google_drive.project_scope import (
    DRIVE_FILE_SCOPE_KIND,
    DRIVE_FOLDER_SCOPE_KIND,
    GoogleDriveSourceScopeResolver,
)
from test.application.project.project_fakes import catalog_document
from test.document_doubles import InMemorySourceIdentityStore


def _identity(scope: str) -> SourceIdentity:
    stamp = datetime(2026, 11, 29, tzinfo=UTC)
    return SourceIdentity(
        reference=SourceReference("file-1", SourceType.GOOGLE_DRIVE),
        connector_id="drive-conn-1",
        scope=scope,
        external_id="gdrive:file:file-1",
        locator="guide.md",
        state="active",
        first_seen_at=stamp,
        last_seen_at=stamp,
        removed_at=None,
    )


def test_drive_scope_resolver_exposes_file_and_folder_scope_kinds() -> None:
    resolver = GoogleDriveSourceScopeResolver()

    assert resolver.scope_kinds == frozenset(
        {DRIVE_FOLDER_SCOPE_KIND, DRIVE_FILE_SCOPE_KIND}
    )
    assert resolver.component_forming_scope_kinds == frozenset()


def test_drive_scope_resolver_returns_exact_file_scope_without_identity_row() -> None:
    resolver = GoogleDriveSourceScopeResolver()
    document = catalog_document("file-1", "google_drive", "drive-conn-1")

    scopes = resolver.scopes_for(document)

    assert {(scope.scope_kind, scope.scope_value) for scope in scopes} == {
        (DRIVE_FILE_SCOPE_KIND, "file-1")
    }


def test_drive_scope_resolver_adds_folder_scope_from_identity_store() -> None:
    identities = InMemorySourceIdentityStore()
    identities.upsert(_identity("gdrive:root:folder-7"))
    resolver = GoogleDriveSourceScopeResolver(identity_store=identities)
    document = catalog_document("file-1", "google_drive", "drive-conn-1")

    scopes = resolver.scopes_for(document)

    assert {(scope.scope_kind, scope.scope_value) for scope in scopes} == {
        (DRIVE_FILE_SCOPE_KIND, "file-1"),
        (DRIVE_FOLDER_SCOPE_KIND, "folder-7"),
    }
