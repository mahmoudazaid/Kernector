from __future__ import annotations

import threading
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


def test_shared_resolver_rereads_identities_between_calls() -> None:
    """Long-lived resolvers must see identity moves (ADR 0011 §7 / #675 review)."""
    identities = InMemorySourceIdentityStore()
    identities.upsert(_identity("gdrive:root:folder-a"))
    resolver = GoogleDriveSourceScopeResolver(identity_store=identities)
    document = catalog_document("file-1", "google_drive", "drive-conn-1")

    first = {(scope.scope_kind, scope.scope_value) for scope in resolver.scopes_for(document)}
    identities.upsert(_identity("gdrive:root:folder-b"))
    second = {(scope.scope_kind, scope.scope_value) for scope in resolver.scopes_for(document)}

    assert first == {(DRIVE_FILE_SCOPE_KIND, "file-1"), (DRIVE_FOLDER_SCOPE_KIND, "folder-a")}
    assert second == {(DRIVE_FILE_SCOPE_KIND, "file-1"), (DRIVE_FOLDER_SCOPE_KIND, "folder-b")}


def test_scan_identity_cache_reuses_for_connection_within_one_scan() -> None:
    calls: list[str] = []

    class _CountingStore(InMemorySourceIdentityStore):
        def for_connection(self, connector_id: str):
            calls.append(connector_id)
            return super().for_connection(connector_id)

    identities = _CountingStore()
    identities.upsert(_identity("gdrive:root:folder-7"))
    resolver = GoogleDriveSourceScopeResolver(identity_store=identities)
    document = catalog_document("file-1", "google_drive", "drive-conn-1")

    with resolver.scan_identity_cache():
        resolver.scopes_for(document)
        resolver.scopes_for(document)

    assert calls == ["drive-conn-1"]
    # Outside the scan cache, a later call must hit the store again.
    resolver.scopes_for(document)
    assert calls == ["drive-conn-1", "drive-conn-1"]


def test_overlapping_scans_on_shared_resolver_do_not_leave_stale_cache() -> None:
    """Cross-thread scan enter/exit must not reinstall another scan's snapshot."""
    identities = InMemorySourceIdentityStore()
    identities.upsert(_identity("gdrive:root:folder-a"))
    resolver = GoogleDriveSourceScopeResolver(identity_store=identities)
    document = catalog_document("file-1", "google_drive", "drive-conn-1")

    a_entered = threading.Event()
    b_entered = threading.Event()
    a_may_exit = threading.Event()
    b_may_exit = threading.Event()
    errors: list[BaseException] = []

    def _scan_a() -> None:
        try:
            with resolver.scan_identity_cache():
                resolver.scopes_for(document)
                a_entered.set()
                assert b_entered.wait(timeout=2)
                a_may_exit.wait(timeout=2)
        except Exception as exc:
            errors.append(exc)

    def _scan_b() -> None:
        try:
            assert a_entered.wait(timeout=2)
            with resolver.scan_identity_cache():
                resolver.scopes_for(document)
                b_entered.set()
                b_may_exit.wait(timeout=2)
        except Exception as exc:
            errors.append(exc)

    thread_a = threading.Thread(target=_scan_a)
    thread_b = threading.Thread(target=_scan_b)
    thread_a.start()
    thread_b.start()
    assert a_entered.wait(timeout=2) and b_entered.wait(timeout=2)
    # A exits while B is still inside its scan (non-LIFO vs instance-level cache).
    a_may_exit.set()
    thread_a.join(timeout=2)
    b_may_exit.set()
    thread_b.join(timeout=2)
    assert not errors

    identities.upsert(_identity("gdrive:root:folder-b"))
    after = {
        (scope.scope_kind, scope.scope_value) for scope in resolver.scopes_for(document)
    }
    assert after == {
        (DRIVE_FILE_SCOPE_KIND, "file-1"),
        (DRIVE_FOLDER_SCOPE_KIND, "folder-b"),
    }
    assert getattr(resolver._scan_local, "cache", None) is None
