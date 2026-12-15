"""Evidence citation validation — existence, access, temporal, relevance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from contracts.predictions import PredictedImpact


class CitationValidationError(ValueError):
    """Raised when a citation fails validation for a confirmed impact."""


@dataclass(frozen=True)
class EvidenceIndexEntry:
    """One resolvable evidence artifact in the cutoff-isolated index."""

    artifact_id: str
    workspace_id: str
    project_id: str
    revision_at: str
    content: str
    supports_targets: frozenset[str]
    supports_kinds: frozenset[str]


@dataclass(frozen=True)
class CitationContext:
    """Auth and cutoff context for citation checks."""

    workspace_id: str
    project_id: str
    evidence_cutoff_at: str
    authorized_artifact_ids: frozenset[str]
    index: dict[str, EvidenceIndexEntry]


def _parse_utc(value: str) -> datetime | None:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def validate_citations_for_impact(
    impact: PredictedImpact,
    *,
    context: CitationContext,
) -> None:
    """
    Fail closed unless every evidence_ref exists, is accessible, temporal, and
    actually supports the claimed impact (kind + target).
    """
    cutoff = _parse_utc(context.evidence_cutoff_at)
    if cutoff is None:
        raise CitationValidationError("invalid evidence_cutoff_at")

    if not impact.evidence_refs:
        raise CitationValidationError("confirmed impact requires evidence_refs")

    for ref in impact.evidence_refs:
        entry = context.index.get(ref)
        if entry is None:
            raise CitationValidationError(f"citation does not resolve: {ref}")

        if (
            entry.workspace_id != context.workspace_id
            or entry.project_id != context.project_id
        ):
            raise CitationValidationError(
                f"citation not in authorized workspace/project: {ref}"
            )

        if ref not in context.authorized_artifact_ids:
            raise CitationValidationError(
                f"caller not authorized to read citation: {ref}"
            )

        revision_at = _parse_utc(entry.revision_at)
        if revision_at is None or revision_at > cutoff:
            raise CitationValidationError(
                f"citation revision after cutoff or invalid: {ref}"
            )

        # Relevance: must support claimed target and kind — resolve alone fails.
        if (
            impact.target_id not in entry.supports_targets
            or impact.kind not in entry.supports_kinds
        ):
            raise CitationValidationError(
                f"citation does not support claimed impact "
                f"({impact.kind}/{impact.target_id}): {ref}"
            )


def validate_prediction_citations(
    impacts: list[PredictedImpact] | tuple[PredictedImpact, ...],
    *,
    context: CitationContext,
) -> None:
    """Validate all confirmed impacts' citations."""
    for impact in impacts:
        validate_citations_for_impact(impact, context=context)
