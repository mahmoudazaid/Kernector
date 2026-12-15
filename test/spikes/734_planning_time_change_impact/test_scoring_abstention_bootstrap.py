"""Abstention→FN and cluster-bootstrap CI scoring."""

from __future__ import annotations

import pytest

from contracts.ground_truth import validate_ground_truth
from contracts.predictions import PredictionContractError, validate_prediction
from contracts.scoring import (
    BinaryCounts,
    cluster_bootstrap_ci,
    dimension_score_from_bootstrap,
    meets_phase1_targets,
    score_dimension,
    score_prediction_against_gt,
)


def _gt(impacts):
    return validate_ground_truth(
        {
            "case_id": "c1",
            "reviewer_a": "a",
            "reviewer_b": "b",
            "status": "dual_reviewed",
            "impacts": impacts,
            "no_impact": len(impacts) == 0,
            "abstained_dimensions": [],
            "evidence_refs": ["e1"] if not impacts else None,
        }
    )


def _pred(**overrides):
    base = {
        "case_id": "c1",
        "config": "A",
        "adapter_version": "0.1.0",
        "pins": {"x": 1},
        "impacts": [],
        "abstained_dimensions": [],
        "unsupported_dimensions": [],
        "no_impact": False,
        "product_gaps": [],
    }
    base.update(overrides)
    return validate_prediction(base)


def test_gt_abstained_dimension_is_unscored() -> None:
    gt = validate_ground_truth(
        {
            "case_id": "c1",
            "reviewer_a": "a",
            "reviewer_b": "b",
            "status": "dual_reviewed",
            "impacts": [
                {
                    "kind": "work_item",
                    "target_id": "WI-1",
                    "evidence_refs": ["e1"],
                }
            ],
            "no_impact": False,
            "abstained_dimensions": ["work_items"],
            "evidence_refs": ["e1"],
        }
    )
    pred = _pred(
        impacts=[
            {
                "kind": "work_item",
                "target_id": "WI-1",
                "evidence_refs": ["e1"],
            }
        ]
    )
    counts = score_prediction_against_gt(pred, gt)
    assert counts["work_items"] == BinaryCounts(0, 0, 0)


def test_abstention_counts_as_fn_when_gt_positive() -> None:
    gt = _gt(
        [
            {
                "kind": "work_item",
                "target_id": "WI-1",
                "evidence_refs": ["e1"],
            }
        ]
    )
    pred = _pred(abstained_dimensions=["work_items"], no_impact=False)
    counts = score_prediction_against_gt(pred, gt)
    assert counts["work_items"].false_negative == 1
    assert counts["work_items"].true_positive == 0


def test_unsupported_counts_as_fn_when_gt_positive() -> None:
    gt = _gt(
        [
            {
                "kind": "test",
                "target_id": "T-1",
                "evidence_refs": ["e1"],
            }
        ]
    )
    pred = _pred(
        unsupported_dimensions=["tests"],
        product_gaps=["no test impact surface"],
    )
    counts = score_prediction_against_gt(pred, gt)
    assert counts["tests"].false_negative == 1


def test_out_of_scope_dimension_is_unscored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contracts import predictions as predictions_mod

    monkeypatch.setitem(
        predictions_mod.CONFIG_OUT_OF_SCOPE_DIMENSIONS,
        "F2",
        frozenset({"work_items", "requirements", "tests"}),
    )
    gt = _gt(
        [
            {
                "kind": "work_item",
                "target_id": "WI-1",
                "evidence_refs": ["e1"],
            }
        ]
    )
    pred = _pred(
        config="F2",
        pins={"config": "F2"},
        out_of_scope_dimensions=["work_items", "requirements", "tests"],
        unsupported_dimensions=["conflicts"],
        product_gaps=["api_contract_only"],
    )
    counts = score_prediction_against_gt(pred, gt)
    assert counts["work_items"] == BinaryCounts(0, 0, 0)
    assert counts["requirements"] == BinaryCounts(0, 0, 0)
    assert counts["tests"] == BinaryCounts(0, 0, 0)


def test_prediction_rejects_oos_outside_empty_allowlist() -> None:
    with pytest.raises(PredictionContractError, match="allowlist"):
        validate_prediction(
            {
                "case_id": "c-e",
                "config": "E",
                "adapter_version": "0.1.0",
                "pins": {"config": "E"},
                "impacts": [],
                "abstained_dimensions": [],
                "unsupported_dimensions": [],
                "out_of_scope_dimensions": ["tests"],
                "no_impact": True,
                "product_gaps": [],
            }
        )


def test_abstention_cannot_shrink_recall_denominator() -> None:
    gt = _gt(
        [
            {
                "kind": "requirement",
                "target_id": "R-1",
                "evidence_refs": ["e1"],
            }
        ]
    )
    pred = _pred(abstained_dimensions=["requirements"])
    counts = score_prediction_against_gt(pred, gt)
    score = score_dimension(counts["requirements"])
    assert score.recall == 0.0
    assert counts["requirements"].false_negative == 1


def test_wilson_alone_does_not_meet_phase1_when_bootstrap_required() -> None:
    score = score_dimension(
        BinaryCounts(true_positive=100, false_positive=0, false_negative=0)
    )
    assert score.ci_method == "wilson"
    assert not meets_phase1_targets(score, require_cluster_bootstrap=True)


def test_cluster_bootstrap_ci_on_synthetic_clusters() -> None:
    rows = []
    for epic in ("E1", "E1", "E2", "E2"):
        rows.append(
            {
                "epic": epic,
                "counts": BinaryCounts(
                    true_positive=5, false_positive=0, false_negative=0
                ),
            }
        )
    boot = cluster_bootstrap_ci(
        rows, cluster_key="epic", dimension="work_items", n_resamples=200, seed=1
    )
    assert boot.ci_method == "cluster_bootstrap"
    assert boot.n_clusters == 2
    assert boot.precision_ci_lower is not None
    assert boot.precision_ci_lower >= 0.9
    score = dimension_score_from_bootstrap(
        boot, BinaryCounts(true_positive=20, false_positive=0, false_negative=0)
    )
    assert meets_phase1_targets(
        score,
        require_cluster_bootstrap=True,
        n_clusters=2,
        n_cases=30,
    )
    assert not meets_phase1_targets(
        score,
        require_cluster_bootstrap=True,
        n_clusters=1,
        n_cases=30,
    )
    assert not meets_phase1_targets(
        score,
        require_cluster_bootstrap=True,
        n_clusters=2,
        n_cases=10,
    )
