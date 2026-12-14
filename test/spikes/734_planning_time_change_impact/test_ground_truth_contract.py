"""GT contract: dual reviewers required; no empty fabricated frozen sets."""

from __future__ import annotations

import pytest

from contracts.ground_truth import GroundTruthContractError, validate_ground_truth


def _impact(**overrides):
    base = {
        "kind": "work_item",
        "target_id": "SHN-200",
        "evidence_refs": ["ev-1"],
    }
    base.update(overrides)
    return base


def _gt(**overrides):
    base = {
        "case_id": "sn-001",
        "reviewer_a": "alice",
        "reviewer_b": "bob",
        "status": "dual_reviewed",
        "impacts": [_impact()],
    }
    base.update(overrides)
    return base


def test_validate_gt_accepts_dual_reviewed() -> None:
    rec = validate_ground_truth(_gt())
    assert rec.status == "dual_reviewed"
    assert len(rec.impacts) == 1


def test_validate_gt_rejects_same_reviewer_when_frozen() -> None:
    with pytest.raises(GroundTruthContractError, match="distinct reviewers"):
        validate_ground_truth(_gt(reviewer_a="alice", reviewer_b="alice", status="frozen"))


def test_validate_gt_rejects_empty_impacts_when_dual_reviewed() -> None:
    with pytest.raises(GroundTruthContractError, match="empty impact"):
        validate_ground_truth(_gt(impacts=[]))


def test_validate_gt_accepts_frozen_no_impact_with_evidence() -> None:
    rec = validate_ground_truth(
        _gt(
            status="frozen",
            impacts=[],
            no_impact=True,
            evidence_refs=["ev-review-conclusion"],
        )
    )
    assert rec.no_impact is True
    assert rec.impacts == ()


def test_validate_gt_accepts_frozen_abstained_dimensions_with_evidence() -> None:
    rec = validate_ground_truth(
        _gt(
            status="frozen",
            impacts=[],
            abstained_dimensions=["work_item", "requirement", "test", "conflict"],
            evidence_refs=["ev-abstain"],
        )
    )
    assert rec.abstained_dimensions == (
        "work_item",
        "requirement",
        "test",
        "conflict",
    )


def test_validate_gt_rejects_empty_impacts_without_evidence_refs() -> None:
    with pytest.raises(GroundTruthContractError, match="evidence_refs"):
        validate_ground_truth(_gt(status="frozen", impacts=[], no_impact=True))


def test_validate_gt_requires_evidence_refs() -> None:
    with pytest.raises(GroundTruthContractError, match="evidence_refs"):
        validate_ground_truth(_gt(impacts=[_impact(evidence_refs=[])]))
