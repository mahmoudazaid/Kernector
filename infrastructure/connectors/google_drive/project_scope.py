"""Google Drive source scope resolution for project associations."""

from __future__ import annotations

from collections.abc import Sequence

from domain.knowledge import CatalogDocument, SourceIdentity, SourceType
from domain.project.models import SourceScope

DRIVE_FOLDER_SCOPE_KIND = "drive_folder"
DRIVE_FILE_SCOPE_KIND = "drive_file"
_FOLDER_PREFIX = "gdrive:root:"


class GoogleDriveSourceScopeResolver:
    """Map Drive documents to exact-file scope and, when known, selected-root scope."""

    def __init__(self, identity_store=None) -> None:
        self._identity_store = identity_store

    @property
    def scope_kinds(self) -> frozenset[str]:
        return frozenset({DRIVE_FOLDER_SCOPE_KIND, DRIVE_FILE_SCOPE_KIND})

    @property
    def component_forming_scope_kinds(self) -> frozenset[str]:
        return frozenset()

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
        identity = _identity_for(document, self._identity_store)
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


def _identity_for(document: CatalogDocument, identity_store) -> SourceIdentity | None:
    if identity_store is None or document.connector_id is None:
        return None
    matches: Sequence[SourceIdentity] = identity_store.for_connection(document.connector_id)
    for identity in matches:
        if identity.reference == document.reference:
            return identity
    return None
