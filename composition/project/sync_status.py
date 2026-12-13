"""Unknown sync-status adapter until #678 ships (#675)."""

from __future__ import annotations

from collections.abc import Sequence

from domain.project.context_outcomes import SyncOutcome
from domain.project.models import SourceAssociation
from domain.project.ports import AssociationSyncStatus


class UnknownSyncStatusAdapter:
    """Return ``unknown`` for every association; never invent timestamps."""

    def statuses_for(
        self,
        project_id: str,
        associations: Sequence[SourceAssociation],
    ) -> tuple[AssociationSyncStatus, ...]:
        del project_id
        return tuple(
            AssociationSyncStatus(
                scope=association.scope,
                last_synced_at=None,
                revision=None,
                last_sync_outcome=SyncOutcome.UNKNOWN,
            )
            for association in associations
        )
