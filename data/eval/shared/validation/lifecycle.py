"""Ground-truth approval and freeze lifecycle checks.

Supports draft -> dual_reviewed -> approved -> frozen. ``gt_freeze_id`` is
allowed only after reviewer, adjudication, owner, evidence, and corpus
integrity gates pass. Current draft packages stay unapproved.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import json

from shared.loaders.dataset import DRIFT_STATUS


class PackageValidationError(ValueError):
    """Raised when a draft benchmark package fails a layout or gate check."""


def load_json(path: Path) -> Any:
    """Load a JSON document."""
    return json.loads(path.read_text(encoding="utf-8"))


LIFECYCLE_STATUSES = frozenset(
    {"draft", "dual_reviewed", "approved", "frozen", "committed_suite"}
)
FREEZE_STATUSES = frozenset({"approved", "frozen"})


def assert_corpus_hash_integrity(
    meta: dict[str, Any], *, observed_sha256: str
) -> None:
    """Validate observed corpus bytes against recorded and approved hashes.

    Draft or drifted datasets may keep an observed hash that differs from a
    previously approved pin. An ``approved`` status requires the observed hash
    to equal ``approved_corpus_sha256``.

    Args:
        meta (dict[str, Any]): Dataset metadata.
        observed_sha256 (str): SHA-256 of the corpus bytes on disk.

    Raises:
        PackageValidationError: If hashes or approval status are inconsistent.
    """
    recorded = str(meta.get("corpus_sha256") or "")
    if observed_sha256 != recorded:
        raise PackageValidationError("corpus hash does not match dataset_meta")
    status = str(meta.get("integrity_status") or "")
    approved = str(meta.get("approved_corpus_sha256") or "")
    if status == "approved":
        if not approved:
            raise PackageValidationError(
                "approved corpus requires approved_corpus_sha256"
            )
        if observed_sha256 != approved:
            raise PackageValidationError(
                "approved corpus hash does not match observed bytes"
            )
        return
    if status == DRIFT_STATUS:
        if approved and observed_sha256 == approved:
            raise PackageValidationError(
                "drift status is inconsistent with a matching approved hash"
            )
        return
    if status in {"", "draft", "unapproved"}:
        return
    raise PackageValidationError(f"unsupported corpus integrity_status={status!r}")


def _reviewers(payload: dict[str, Any]) -> list[dict[str, Any]]:
    reviewers = payload.get("reviewers")
    if not isinstance(reviewers, list):
        return []
    return [item for item in reviewers if isinstance(item, dict)]


def _assert_distinct_recorded_reviewers(payload: dict[str, Any], *, label: str) -> None:
    reviewers = _reviewers(payload)
    if len(reviewers) < 2:
        raise PackageValidationError(f"{label} requires two recorded reviewers")
    identities = []
    for reviewer in reviewers:
        identity = str(reviewer.get("reviewer_id") or "").strip()
        decision = str(reviewer.get("decision") or "").strip()
        recorded_at = str(reviewer.get("recorded_at") or "").strip()
        if not identity:
            raise PackageValidationError(f"{label} reviewer identity is required")
        if not decision:
            raise PackageValidationError(f"{label} reviewer decision is required")
        if not recorded_at:
            raise PackageValidationError(f"{label} reviewer timestamp is required")
        identities.append(identity)
    if len(set(identities)) != len(identities):
        raise PackageValidationError(f"{label} reviewers must be distinct")
    decisions = {str(item.get("decision") or "").strip() for item in reviewers}
    if len(decisions) > 1:
        adjudication = payload.get("adjudication")
        if not isinstance(adjudication, dict):
            raise PackageValidationError(f"{label} disagreement requires adjudication")
        adjudicator = str(adjudication.get("adjudicator") or "").strip()
        decision = str(adjudication.get("adjudication_decision") or "").strip()
        if not adjudicator or not decision:
            raise PackageValidationError(
                f"{label} disagreement requires recorded adjudication"
            )


def _assert_owner_and_integrity(payload: dict[str, Any], *, label: str) -> None:
    owner = payload.get("owner_approval")
    if not isinstance(owner, dict) or owner.get("approved") is not True:
        raise PackageValidationError(f"{label} requires owner approval")
    if not str(owner.get("approver_id") or "").strip():
        raise PackageValidationError(f"{label} owner approver_id is required")
    if not str(owner.get("recorded_at") or "").strip():
        raise PackageValidationError(f"{label} owner approval timestamp is required")
    evidence = payload.get("evidence_integrity")
    if not isinstance(evidence, dict):
        raise PackageValidationError(f"{label} requires evidence integrity records")
    dataset_sha = str(evidence.get("dataset_sha256") or "").strip()
    approved_sha = str(evidence.get("approved_corpus_sha256") or "").strip()
    status = str(evidence.get("corpus_integrity_status") or "").strip()
    if not dataset_sha or not approved_sha:
        raise PackageValidationError(f"{label} evidence hashes are required")
    if status == DRIFT_STATUS:
        raise PackageValidationError(
            f"{label} freeze blocked while corpus hash drift awaits reapproval"
        )
    if status != "approved":
        raise PackageValidationError(
            f"{label} freeze requires corpus_integrity_status=approved"
        )
    if dataset_sha != approved_sha:
        raise PackageValidationError(
            f"{label} approved corpus hash does not match dataset hash"
        )


def assert_package_lifecycle(package_dir: Path) -> None:
    """Validate approval and freeze fields for one package.

    Args:
        package_dir (Path): Benchmark package directory.

    Raises:
        PackageValidationError: If lifecycle gates fail.
    """
    for name in ("cases.json", "ground_truth.json", "manifest.json"):
        payload = load_json(package_dir / name)
        if not isinstance(payload, dict):
            raise PackageValidationError(f"{package_dir}/{name} must be an object")
        approval = str(payload.get("approval_status") or "draft")
        frozen = payload.get("frozen") is True
        dual = payload.get("dual_reviewed") is True
        freeze_id = payload.get("gt_freeze_id")
        label = f"{package_dir}/{name}"
        if approval not in LIFECYCLE_STATUSES:
            raise PackageValidationError(
                f"{label} approval_status={approval!r} is not a lifecycle status"
            )
        if approval == "committed_suite" and frozen:
            raise PackageValidationError(
                f"{label} committed_suite must not also claim freeze"
            )
        if frozen and not dual:
            raise PackageValidationError(f"{label} frozen without dual review")
        if approval in {"approved", "frozen", "dual_reviewed"} and not dual:
            raise PackageValidationError(
                f"{label} approval_status={approval!r} without dual review"
            )
        needs_freeze_gates = frozen or approval in FREEZE_STATUSES or bool(freeze_id)
        if approval in {"draft", "committed_suite"} and freeze_id:
            raise PackageValidationError(
                f"{label} must not set gt_freeze_id before approval"
            )
        if approval == "dual_reviewed" and freeze_id:
            raise PackageValidationError(
                f"{label} must not set gt_freeze_id before approval"
            )
        if needs_freeze_gates:
            if not freeze_id or not isinstance(freeze_id, str) or not freeze_id.strip():
                raise PackageValidationError(f"{label} freeze requires gt_freeze_id")
            _assert_distinct_recorded_reviewers(payload, label=label)
            _assert_owner_and_integrity(payload, label=label)
        elif approval == "dual_reviewed":
            _assert_distinct_recorded_reviewers(payload, label=label)
