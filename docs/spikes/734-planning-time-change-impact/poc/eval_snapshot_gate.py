"""Shared planning-snapshot and Graphify revision gates for Config B/C."""

from __future__ import annotations

from typing import Any

from contracts.eligibility import planning_snapshot_reconstructable
from contracts.snapshot_policy import SnapshotPolicyError, require_mode_snapshot


def enforce_planning_snapshot(
    planning_snapshot: dict[str, Any],
    *,
    evidence_cutoff_at: str,
    evaluation_mode: str,
    error_cls: type[Exception],
) -> None:
    """Apply Config A snapshot rules to Graphify configurations.

    Args:
        planning_snapshot (dict[str, Any]): Planning snapshot for the case.
        evidence_cutoff_at (str): Trusted evaluation cutoff.
        evaluation_mode (str): ``exploratory`` or ``acceptance``.
        error_cls (type[Exception]): Runner error type to raise.

    Raises:
        Exception: ``error_cls`` when snapshot origin, reconstructability, or
            cutoff is invalid.
    """
    if not planning_snapshot_reconstructable(planning_snapshot):
        raise error_cls("planning snapshot not reconstructable")
    if evaluation_mode == "acceptance" or planning_snapshot.get("snapshot_origin"):
        try:
            require_mode_snapshot(
                planning_snapshot, evaluation_mode=evaluation_mode
            )
        except SnapshotPolicyError as exc:
            raise error_cls(str(exc)) from exc
    snapshot_cutoff = str(planning_snapshot.get("evidence_cutoff_at") or "")
    if snapshot_cutoff != evidence_cutoff_at:
        raise error_cls(
            "planning snapshot evidence_cutoff_at must equal ctx.evidence_cutoff_at"
        )


def graphify_revision_at(
    graphify: Any,
    planning_snapshot: dict[str, Any],
    *,
    evidence_cutoff_at: str,
    error_cls: type[Exception],
) -> str:
    """Return a Graphify revision timestamp at or before the cutoff.

    Args:
        graphify (Any): Retrieval object that may carry ``revision_at``.
        planning_snapshot (dict[str, Any]): Planning snapshot fallback.
        evidence_cutoff_at (str): Trusted evaluation cutoff.
        error_cls (type[Exception]): Runner error type to raise.

    Returns:
        str: Revision timestamp used for citation indexing.

    Raises:
        Exception: ``error_cls`` when the revision is missing or after cutoff.
    """
    revision = str(
        getattr(graphify, "revision_at", "") or planning_snapshot.get("revision_at") or ""
    )
    if not revision:
        raise error_cls("graphify revision_at missing")
    if revision > evidence_cutoff_at:
        raise error_cls("graphify revision_at is after evidence cutoff")
    return revision


def acceptance_grade_for_snapshot(
    *,
    tagged_acceptance_grade: bool,
    planning_snapshot: dict[str, Any],
) -> bool:
    """Reject acceptance grade for synthesized current-content snapshots.

    Args:
        tagged_acceptance_grade (bool): Grade from evaluation-mode tagging.
        planning_snapshot (dict[str, Any]): Planning snapshot for the case.

    Returns:
        bool: Acceptance grade after snapshot-origin enforcement.
    """
    if str(planning_snapshot.get("snapshot_origin") or "") == "current_content":
        return False
    return bool(tagged_acceptance_grade)
