"""Per-context outcome vocabulary for project awareness (ADR 0011 §10.5, #675)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from domain.project.errors import ProjectInputError
from domain.project.models import SourceScope, require_token


class ContextOutcome(StrEnum):
    """Fixed core outcomes for each context on a bundle (ADR 0011 §10.5)."""

    AVAILABLE = "available"
    EMPTY = "empty"
    NOT_ASSOCIATED = "not_associated"
    UNSUPPORTED = "unsupported"
    STALE_ONLY = "stale_only"
    EXCLUDED_BY_PURPOSE = "excluded_by_purpose"


class SyncOutcome(StrEnum):
    """Per-association sync result (#675; real adapter in #678)."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NEVER_RUN = "never_run"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class AssociationSyncReport:
    """As-of and sync outcome for one confirmed association under a context."""

    scope: SourceScope
    last_synced_at: datetime | None
    revision: str | None
    last_sync_outcome: SyncOutcome
    diagnostic: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.scope, SourceScope):
            raise ProjectInputError(
                f"scope must be a SourceScope, got {type(self.scope).__name__}"
            )
        if not isinstance(self.last_sync_outcome, SyncOutcome):
            raise ProjectInputError("last_sync_outcome must be a SyncOutcome")
        if self.revision is not None and (
            not isinstance(self.revision, str) or not self.revision.strip()
        ):
            raise ProjectInputError("revision must be a non-empty string when set")
        if self.diagnostic is not None:
            require_token(self.diagnostic, "diagnostic")


@dataclass(frozen=True, slots=True)
class ContextStatusEntry:
    """Exactly one outcome for a context, plus per-association as-of data."""

    context: str
    status: ContextOutcome
    associations: tuple[AssociationSyncReport, ...] = ()

    def __post_init__(self) -> None:
        require_token(self.context, "context")
        if not isinstance(self.status, ContextOutcome):
            raise ProjectInputError("status must be a ContextOutcome")
        if not isinstance(self.associations, tuple) or not all(
            isinstance(item, AssociationSyncReport) for item in self.associations
        ):
            raise ProjectInputError(
                "associations must be a tuple of AssociationSyncReport"
            )
        if self.status is ContextOutcome.NOT_ASSOCIATED and self.associations:
            raise ProjectInputError("not_associated status must have no associations")
