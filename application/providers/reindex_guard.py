"""Fail-closed retrieval guard for embedding profile cutover (#464)."""

from __future__ import annotations

from domain.knowledge import CatalogStatus, ProcessingProfile
from domain.ports import DocumentCatalog

__all__ = ["ReindexRequired", "require_ready_processing_fingerprint"]


class ReindexRequired(Exception):
    """READY catalog rows do not match the current processing fingerprint."""


def require_ready_processing_fingerprint(
    catalog: DocumentCatalog, profile: ProcessingProfile
) -> None:
    """Raise ``ReindexRequired`` when any READY row is missing or mismatches.

    Legacy NULL fingerprints are treated as not matching so retrieval cannot
    silently mix vectors built under an unknown profile.
    """
    current = profile.fingerprint
    for document in catalog.all():
        if document.status is not CatalogStatus.READY:
            continue
        stored = document.processing_fingerprint
        if stored is None or stored != current:
            raise ReindexRequired(
                "workspace documents require reindex before retrieval"
            )
