"""Google Drive source scope resolution for project associations."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from domain.knowledge import CatalogDocument, SourceIdentity, SourceType
from domain.project.models import SourceScope

DRIVE_FOLDER_SCOPE_KIND = "drive_folder"
DRIVE_FILE_SCOPE_KIND = "drive_file"
_FOLDER_PREFIX = "gdrive:root:"


class GoogleDriveSourceScopeResolver:
    """Map Drive documents to exact-file scope and, when known, selected-root scope."""

    def __init__(self, identity_store=None) -> None:
        self._identity_store = identity_store
        # Per-thread scan snapshot so overlapping assemble scans on a shared
        # resolver cannot leak a permanent cache (ADR 0011 §7 / #675 review).
        self._scan_local = threading.local()

    @property
    def scope_kinds(self) -> frozenset[str]:
        return frozenset({DRIVE_FOLDER_SCOPE_KIND, DRIVE_FILE_SCOPE_KIND})

    @property
    def component_forming_scope_kinds(self) -> frozenset[str]:
        return frozenset()

    @contextmanager
    def scan_identity_cache(self) -> Iterator[None]:
        """Cache ``for_connection`` loads for one assemble scan on this thread."""
        previous = getattr(self._scan_local, "cache", None)
        self._scan_local.cache = {}
        try:
            yield
        finally:
            self._scan_local.cache = previous

    def scopes_for(self, document: CatalogDocument) -> tuple[SourceScope, ...]:
        if (
            document.reference.source_type != SourceType.GOOGLE_DRIVE
            or document.connector_id is None
        ):
            return ()
        scopes = [
            SourceScope(
                document.connector_id,
                DRIVE_FILE_SCOPE_KIND,
                document.reference.source_id,
            )
        ]
        identity = self._identity_for(document)
        if identity is not None and identity.scope.startswith(_FOLDER_PREFIX):
            scopes.append(
                SourceScope(
                    document.connector_id,
                    DRIVE_FOLDER_SCOPE_KIND,
                    identity.scope[len(_FOLDER_PREFIX) :],
                )
            )
        deduped: dict[tuple[str, str, str], SourceScope] = {
            (scope.connector_id, scope.scope_kind, scope.scope_value): scope
            for scope in scopes
        }
        return tuple(deduped.values())

    def path_for(self, document: CatalogDocument) -> str | None:
        return None

    def _load_identities(self, connector_id: str) -> tuple[SourceIdentity, ...]:
        if self._identity_store is None:
            return ()
        return tuple(self._identity_store.for_connection(connector_id))

    def _identities(self, connector_id: str) -> tuple[SourceIdentity, ...]:
        cache = getattr(self._scan_local, "cache", None)
        if cache is None:
            return self._load_identities(connector_id)
        cached = cache.get(connector_id)
        if cached is not None:
            return cached
        rows = self._load_identities(connector_id)
        cache[connector_id] = rows
        return rows

    def _identity_for(self, document: CatalogDocument) -> SourceIdentity | None:
        if document.connector_id is None:
            return None
        for identity in self._identities(document.connector_id):
            if identity.reference == document.reference:
                return identity
        return None
