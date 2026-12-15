"""Planning-time evidence packs — prediction inputs only."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from contracts.cases import CaseContractError, validate_case
from contracts.eligibility import planning_snapshot_reconstructable


class EvidencePackError(ValueError):
    """Raised when an evidence pack violates reconstructability rules."""


REQUIRED_PACK_FIELDS = (
    "case_id",
    "source_id",
    "evidence_cutoff_at",
    "planning_revision_id",
    "content_hash",
    "revision_at",
    "artifacts",
)


@dataclass(frozen=True)
class EvidencePack:
    """Cut-off-bounded evidence for one case."""

    case_id: str
    source_id: str
    evidence_cutoff_at: str
    planning_revision_id: str
    content_hash: str
    revision_at: str
    artifacts: tuple[dict[str, Any], ...]
    raw: dict[str, Any]


def validate_evidence_pack(raw: dict[str, Any]) -> EvidencePack:
    """Validate evidence pack; require reconstructable historical revision."""
    if not isinstance(raw, dict):
        raise EvidencePackError("evidence pack must be an object")

    forbidden = {"ground_truth", "expected_impacts", "gold", "labels"}
    present = forbidden.intersection(raw)
    if present:
        raise EvidencePackError(
            f"evidence pack must not include GT fields: {sorted(present)}"
        )

    missing = [
        f
        for f in REQUIRED_PACK_FIELDS
        if f not in raw or raw[f] in (None, "")
    ]
    if missing:
        raise EvidencePackError(f"missing required fields: {missing}")

    if not isinstance(raw["artifacts"], list):
        raise EvidencePackError("artifacts must be a list")

    if not planning_snapshot_reconstructable(raw):
        raise EvidencePackError(
            "planning snapshot is not reconstructable from verified revision "
            "at/before evidence_cutoff_at"
        )

    return EvidencePack(
        case_id=str(raw["case_id"]),
        source_id=str(raw["source_id"]),
        evidence_cutoff_at=str(raw["evidence_cutoff_at"]),
        planning_revision_id=str(raw["planning_revision_id"]),
        content_hash=str(raw["content_hash"]),
        revision_at=str(raw["revision_at"]),
        artifacts=tuple(a for a in raw["artifacts"] if isinstance(a, dict)),
        raw=raw,
    )


def write_case_definition(cases_dir: Path, raw: dict[str, Any]) -> Path:
    """Persist a validated prediction-only case definition."""
    case = validate_case(raw)
    cases_dir.mkdir(parents=True, exist_ok=True)
    path = cases_dir / f"{case.case_id}.json"
    path.write_text(json.dumps(raw, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_evidence_pack(evidence_dir: Path, raw: dict[str, Any]) -> Path:
    """Persist a validated reconstructable evidence pack."""
    pack = validate_evidence_pack(raw)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    path = evidence_dir / f"{pack.case_id}.json"
    path.write_text(json.dumps(raw, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


# Re-export for writers that fail closed on GT leakage via cases.
__all__ = [
    "CaseContractError",
    "EvidencePack",
    "EvidencePackError",
    "validate_evidence_pack",
    "write_case_definition",
    "write_evidence_pack",
]
