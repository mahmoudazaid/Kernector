"""Enumerate workspaces whose READY indexes mismatch the current embedding profile (#521)."""

from __future__ import annotations

from collections.abc import Collection
from typing import Protocol

from application.providers.embedding_identity import equivalent_processing_fingerprints
from domain.knowledge import ProcessingProfile

__all__ = [
    "ListWorkspacesNeedingEmbeddingReindex",
    "WorkspaceFingerprintInventory",
]


class WorkspaceFingerprintInventory(Protocol):
    """Catalog seam: workspaces with READY rows needing rebuild for a fingerprint."""

    def workspace_ids_needing_reindex(
        self, acceptable_fingerprints: Collection[str]
    ) -> tuple[str, ...]:
        """Return sorted workspace ids with READY NULL/mismatched fingerprints."""
        ...


class ListWorkspacesNeedingEmbeddingReindex:
    """List every workspace that must rebuild before using the new shared embedding."""

    def __init__(self, *, inventory: WorkspaceFingerprintInventory) -> None:
        self._inventory = inventory

    def execute(self, profile: ProcessingProfile) -> tuple[str, ...]:
        """Return workspace ids whose READY indexes do not match *profile*."""
        return self._inventory.workspace_ids_needing_reindex(
            equivalent_processing_fingerprints(profile)
        )
