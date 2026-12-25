"""Evidence citation validation — existence, access, temporal, relevance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from shared.schemas.predictions import PredictedImpact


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


@dataclass(frozen=True)
class ClaimCitationDiagnosis:
    """Per-claim citation diagnosis (does not short-circuit)."""

    target_id: str
    kind: str
    valid: bool
    error: str | None


@dataclass(frozen=True)
class CitationValiditySummary:
    """Aggregate citation validity with explicit numerators/denominators."""

    case_status: str
    case_valid: bool | None
    claim_valid_count: int
    claim_total: int

    @property
    def claim_level_rate(self) -> float | None:
        if self.claim_total <= 0:
            return None
        return self.claim_valid_count / self.claim_total


def diagnose_prediction_citations(
    impacts: list[PredictedImpact] | tuple[PredictedImpact, ...],
    *,
    context: CitationContext,
) -> tuple[ClaimCitationDiagnosis, ...]:
    """Validate every claim for diagnostics; overall remains fail-closed elsewhere."""
    diagnoses: list[ClaimCitationDiagnosis] = []
    for impact in impacts:
        try:
            validate_citations_for_impact(impact, context=context)
            diagnoses.append(
                ClaimCitationDiagnosis(
                    target_id=impact.target_id,
                    kind=impact.kind,
                    valid=True,
                    error=None,
                )
            )
        except CitationValidationError as exc:
            diagnoses.append(
                ClaimCitationDiagnosis(
                    target_id=impact.target_id,
                    kind=impact.kind,
                    valid=False,
                    error=str(exc),
                )
            )
    return tuple(diagnoses)


def summarize_citation_validity(
    diagnoses: list[ClaimCitationDiagnosis]
    | tuple[ClaimCitationDiagnosis, ...]
    | ClaimCitationDiagnosis,
) -> CitationValiditySummary:
    """
    Summarize citation validity from claim diagnoses.

    Empty diagnoses → NOT_APPLICABLE (no claims requiring citations).
    """
    if isinstance(diagnoses, ClaimCitationDiagnosis):
        items: tuple[ClaimCitationDiagnosis, ...] = (diagnoses,)
    else:
        items = tuple(diagnoses)
    if not items:
        return CitationValiditySummary(
            case_status="not_applicable",
            case_valid=None,
            claim_valid_count=0,
            claim_total=0,
        )
    valid_count = sum(1 for d in items if d.valid)
    all_valid = valid_count == len(items)
    return CitationValiditySummary(
        case_status="valid" if all_valid else "invalid",
        case_valid=all_valid,
        claim_valid_count=valid_count,
        claim_total=len(items),
    )
