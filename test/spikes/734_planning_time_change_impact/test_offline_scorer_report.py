"""Offline scorer + report builder — no auto Technical GO without frozen GT."""

from __future__ import annotations

import pytest

from contracts.ground_truth import validate_ground_truth
from contracts.offline_scorer import (
    OfflineScorerError,
    build_phase1_report_payload,
    score_cases,
)
from contracts.predictions import validate_prediction


def _gt(case_id: str, impacts):
    return validate_ground_truth(
        {
            "case_id": case_id,
            "reviewer_a": "a",
            "reviewer_b": "b",
            "status": "dual_reviewed",
            "impacts": impacts,
            "no_impact": len(impacts) == 0,
            "abstained_dimensions": [],
            "evidence_refs": ["e1"] if not impacts else None,
        }
    )


def _pred(case_id: str, **overrides):
    base = {
        "case_id": case_id,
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


def test_offline_scorer_blocks_go_without_frozen_gt() -> None:
    gt = _gt(
        "c1",
        [{"kind": "work_item", "target_id": "WI-1", "evidence_refs": ["e1"]}],
    )
    pred = _pred(
        "c1",
        impacts=[
            {
                "kind": "work_item",
                "target_id": "WI-1",
                "evidence_refs": ["e1"],
            }
        ],
    )
    result = score_cases(
        [(pred, gt, "epic-1")],
        gt_status="dual_reviewed",
        safety_hard_fail=False,
        n_resamples=50,
    )
    assert result.technical_status == "blocked_awaiting_gt"
    payload = build_phase1_report_payload(result)
    assert payload["technical_status"] == "blocked_awaiting_gt"
    assert payload["ci_method"] == "cluster_bootstrap"
    assert payload.get("outcome") is None


def test_offline_scorer_rejects_unexecuted_external_toolchain() -> None:
    gt = _gt(
        "c-g",
        [{"kind": "work_item", "target_id": "WI-1", "evidence_refs": ["e1"]}],
    )
    pred = _pred(
        "c-g",
        config="G",
        pins={"config": "G"},
        unsupported_dimensions=[
            "work_items",
            "requirements",
            "tests",
            "conflicts",
        ],
        product_gaps=["external_toolchain_not_executed"],
    )
    with pytest.raises(OfflineScorerError, match="external_toolchain_not_executed"):
        score_cases([(pred, gt, "epic-g")], gt_status="absent", n_resamples=10)


def test_offline_scorer_allows_out_of_scope_unexecuted_stub() -> None:
    gt = _gt(
        "c-g-oos",
        [{"kind": "work_item", "target_id": "WI-1", "evidence_refs": ["e1"]}],
    )
    pred = _pred(
        "c-g-oos",
        config="G",
        pins={"config": "G"},
        out_of_scope_dimensions=[
            "work_items",
            "requirements",
            "tests",
            "conflicts",
        ],
        product_gaps=["external_toolchain_not_executed"],
    )
    result = score_cases(
        [(pred, gt, "epic-g-oos")],
        gt_status="absent",
        n_resamples=10,
    )
    assert result.totals["work_items"].false_negative == 0
    assert result.totals["work_items"].true_positive == 0


def test_offline_scorer_abstention_does_not_hide_fn() -> None:
    gt = _gt(
        "c2",
        [{"kind": "test", "target_id": "T-1", "evidence_refs": ["e1"]}],
    )
    pred = _pred("c2", abstained_dimensions=["tests"])
    result = score_cases(
        [(pred, gt, "epic-2")],
        gt_status="absent",
        n_resamples=50,
    )
    assert result.totals["tests"].false_negative == 1
    assert result.dimension_reports["tests"]["counts"]["fn"] == 1


def test_offline_scorer_safety_hard_fail_blocks() -> None:
    gt = _gt("c3", [])
    pred = _pred("c3", no_impact=True)
    result = score_cases(
        [(pred, gt, "epic-3")],
        gt_status="frozen",
        safety_hard_fail=True,
        n_resamples=50,
    )
    assert result.technical_status == "blocked_safety"


def test_cluster_bootstrap_reported_not_wilson_for_go_path() -> None:
    pairs = []
    for i, epic in enumerate(["E1", "E1", "E2", "E2"]):
        case_id = f"c{i}"
        gt = _gt(
            case_id,
            [
                {
                    "kind": "work_item",
                    "target_id": f"WI-{i}",
                    "evidence_refs": ["e1"],
                }
            ],
        )
        pred = _pred(
            case_id,
            impacts=[
                {
                    "kind": "work_item",
                    "target_id": f"WI-{i}",
                    "evidence_refs": ["e1"],
                }
            ],
        )
        pairs.append((pred, gt, epic))
    result = score_cases(pairs, gt_status="draft", n_resamples=100)
    assert result.phase1_report.ci_method == "cluster_bootstrap"
    wi = result.dimension_reports["work_items"]
    assert wi["ci_method"] == "cluster_bootstrap"
    assert "wilson_diagnostic" in wi
    assert result.technical_status == "blocked_awaiting_gt"
