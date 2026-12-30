"""Seven-check evidence matrix for #608 (ADR 0017 §4.1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


EVIDENCE_TIERS = frozenset({"declared", "schema_supported", "runtime_verified"})
SURFACES = frozenset({"cli", "hosted", "n/a"})
AVAILABILITY_STATUSES = frozenset(
    {"unsupported", "unverified", "blocked", "not_applicable", "measured"}
)
CHECK_IDS = frozenset(range(1, 8))


class EvidenceMatrixError(ValueError):
    """Raised when a seven-check record violates the contract."""


@dataclass(frozen=True)
class SevenCheckRecord:
    """One cell in the seven-check matrix."""

    check_id: int
    answer: bool
    evidence_tier: str
    surface: str
    availability_status: str
    sources: tuple[str, ...]
    notes: str
    raw: dict[str, Any]


def _coerce_answer(raw: Any) -> bool:
    """Unknown / missing answers fail closed as no (ticket policy)."""
    if raw is True or raw is False:
        return raw
    if isinstance(raw, str):
        lowered = raw.strip().lower()
        if lowered in {"yes", "true", "y"}:
            return True
        if lowered in {"no", "false", "n", "unknown", ""}:
            return False
    # unknown / None / other → no
    return False


def validate_seven_check(raw: dict[str, Any]) -> SevenCheckRecord:
    """Validate and normalize one seven-check record."""
    if not isinstance(raw, dict):
        raise EvidenceMatrixError("seven-check record must be an object")

    check_id = raw.get("check_id")
    if not isinstance(check_id, int) or check_id not in CHECK_IDS:
        raise EvidenceMatrixError(f"check_id must be 1..7, got {check_id!r}")

    evidence_tier = str(raw.get("evidence_tier") or "")
    if evidence_tier not in EVIDENCE_TIERS:
        raise EvidenceMatrixError(
            f"evidence_tier must be one of {sorted(EVIDENCE_TIERS)}"
        )

    surface = str(raw.get("surface") or "")
    if surface not in SURFACES:
        raise EvidenceMatrixError(f"surface must be one of {sorted(SURFACES)}")

    availability_status = str(raw.get("availability_status") or "")
    if availability_status not in AVAILABILITY_STATUSES:
        raise EvidenceMatrixError(
            f"availability_status must be one of {sorted(AVAILABILITY_STATUSES)}"
        )

    sources_raw = raw.get("sources")
    if sources_raw is None:
        sources: tuple[str, ...] = ()
    elif not isinstance(sources_raw, list):
        raise EvidenceMatrixError("sources must be a list")
    else:
        sources = tuple(str(s) for s in sources_raw)

    # Hosted Jira claims must not be inferred from CLI-only measurements.
    if surface == "cli" and check_id in {1, 2, 3} and raw.get("answer") is True:
        raise EvidenceMatrixError(
            "CLI surface cannot claim yes for hosted Jira checks 1–3"
        )

    answer = _coerce_answer(raw.get("answer"))
    notes = str(raw.get("notes") or "")

    return SevenCheckRecord(
        check_id=check_id,
        answer=answer,
        evidence_tier=evidence_tier,
        surface=surface,
        availability_status=availability_status,
        sources=sources,
        notes=notes,
        raw=dict(raw),
    )


def validate_matrix(records: list[dict[str, Any]]) -> tuple[SevenCheckRecord, ...]:
    """Validate a full matrix; require coverage for checks 1–7 (any surface)."""
    if not isinstance(records, list) or not records:
        raise EvidenceMatrixError("matrix must be a non-empty list")
    validated = tuple(validate_seven_check(r) for r in records)
    seen = {r.check_id for r in validated}
    missing = CHECK_IDS - seen
    if missing:
        raise EvidenceMatrixError(f"missing check_ids: {sorted(missing)}")
    return validated


def unknown_as_no(answer: Any) -> bool:
    """Public helper: unknown answers count as no."""
    return _coerce_answer(answer)
