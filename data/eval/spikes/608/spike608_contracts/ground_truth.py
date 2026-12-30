"""Curated ground-truth records for #608 (not raw PR file lists)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


ALLOWED_GT_STATUS = frozenset({"draft", "dual_reviewed", "frozen"})


class GroundTruthError(ValueError):
    """Raised when GT curation contract is violated."""


@dataclass(frozen=True)
class GroundTruthRecord:
    """Independently curated affected files/tests for one case."""

    case_id: str
    status: str
    reviewer_a: str
    reviewer_b: str
    affected_files: tuple[str, ...]
    affected_tests: tuple[str, ...]
    excluded_paths: tuple[dict[str, str], ...]
    disagreements: tuple[str, ...]
    notes: str
    raw: dict[str, Any]


def validate_ground_truth(raw: dict[str, Any]) -> GroundTruthRecord:
    """Validate curated GT; reject unreviewed all-files dumps as frozen."""
    if not isinstance(raw, dict):
        raise GroundTruthError("ground truth must be an object")
    required = (
        "case_id",
        "status",
        "reviewer_a",
        "reviewer_b",
        "affected_files",
        "affected_tests",
        "excluded_paths",
    )
    missing = [f for f in required if f not in raw]
    if missing:
        raise GroundTruthError(f"missing fields: {missing}")

    status = str(raw["status"])
    if status not in ALLOWED_GT_STATUS:
        raise GroundTruthError(f"status must be one of {sorted(ALLOWED_GT_STATUS)}")

    reviewer_a = str(raw["reviewer_a"]).strip()
    reviewer_b = str(raw["reviewer_b"]).strip()
    if status in {"dual_reviewed", "frozen"}:
        if not reviewer_a or not reviewer_b:
            raise GroundTruthError(
                "reviewer_a and reviewer_b are required when status is "
                "dual_reviewed or frozen"
            )
        if reviewer_a == reviewer_b:
            raise GroundTruthError("dual review requires two distinct reviewers")
    # draft may omit named humans until PROTOCOL §5 dual review completes.

    for key in ("affected_files", "affected_tests"):
        if not isinstance(raw[key], list):
            raise GroundTruthError(f"{key} must be a list")

    excluded = raw["excluded_paths"]
    if not isinstance(excluded, list):
        raise GroundTruthError("excluded_paths must be a list")
    normalized_excluded: list[dict[str, str]] = []
    for item in excluded:
        if not isinstance(item, dict) or "path" not in item or "reason" not in item:
            raise GroundTruthError(
                "each excluded_paths entry needs path and reason"
            )
        normalized_excluded.append(
            {"path": str(item["path"]), "reason": str(item["reason"])}
        )

    if status == "frozen" and raw.get("curation_method") == "all_pr_files":
        raise GroundTruthError(
            "frozen GT must not use all_pr_files without independent curation"
        )

    disagreements_raw = raw.get("disagreements") or []
    if not isinstance(disagreements_raw, list):
        raise GroundTruthError("disagreements must be a list")

    return GroundTruthRecord(
        case_id=str(raw["case_id"]),
        status=status,
        reviewer_a=reviewer_a,
        reviewer_b=reviewer_b,
        affected_files=tuple(str(p) for p in raw["affected_files"]),
        affected_tests=tuple(str(p) for p in raw["affected_tests"]),
        excluded_paths=tuple(normalized_excluded),
        disagreements=tuple(str(d) for d in disagreements_raw),
        notes=str(raw.get("notes") or ""),
        raw=dict(raw),
    )


def all_gt_paths(record: GroundTruthRecord) -> tuple[str, ...]:
    """Union of affected files and tests for scoring."""
    seen: set[str] = set()
    out: list[str] = []
    for path in (*record.affected_files, *record.affected_tests):
        if path not in seen:
            seen.add(path)
            out.append(path)
    return tuple(out)
