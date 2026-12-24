"""Snapshot origin policy for exploratory vs acceptance evaluation.

Structurally reconstructable snapshots are not automatically acceptance-grade.
Current-content hashes synthesized from a retrospective corpus are exploratory
only. Acceptance requires ``snapshot_origin=historical_revision``.
"""

from __future__ import annotations

from typing import Any

from contracts.eligibility import planning_snapshot_reconstructable
from contracts.evaluation_modes import EvaluationMode

ALLOWED_ORIGINS = frozenset({"historical_revision", "current_content"})


class SnapshotPolicyError(ValueError):
    """Raised when a snapshot cannot be used in the requested evaluation mode."""


def require_mode_snapshot(
    snapshot: dict[str, Any],
    *,
    evaluation_mode: str,
) -> dict[str, Any]:
    """
    Return a tagged snapshot copy allowed for *evaluation_mode*.

    Args:
        snapshot (dict[str, Any]): Planning snapshot candidate.
        evaluation_mode (str): ``exploratory`` or ``acceptance``.

    Returns:
        dict[str, Any]: Snapshot copy with origin and acceptance_grade tags.

    Raises:
        SnapshotPolicyError: Mode, reconstructability, or origin is invalid.
    """
    if evaluation_mode not in {mode.value for mode in EvaluationMode}:
        raise SnapshotPolicyError(f"unknown evaluation_mode: {evaluation_mode!r}")
    if not planning_snapshot_reconstructable(snapshot):
        raise SnapshotPolicyError("planning snapshot not reconstructable")
    origin = str(snapshot.get("snapshot_origin") or "").strip()
    if origin not in ALLOWED_ORIGINS:
        raise SnapshotPolicyError(
            "snapshot_origin must be historical_revision or current_content"
        )
    if evaluation_mode == EvaluationMode.ACCEPTANCE.value:
        if origin != "historical_revision":
            raise SnapshotPolicyError(
                "acceptance requires a historical_revision planning snapshot"
            )
    tagged = dict(snapshot)
    tagged["snapshot_origin"] = origin
    tagged["acceptance_grade"] = (
        evaluation_mode == EvaluationMode.ACCEPTANCE.value
        and origin == "historical_revision"
    )
    return tagged
