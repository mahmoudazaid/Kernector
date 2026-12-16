"""#734 exploratory vs acceptance mode separation."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[3]
_SPIKE = _REPO / "data" / "eval" / "spikes" / "734"
_SCRIPTS = _SPIKE / "scripts"

sys.path.insert(0, str(_SPIKE))

from contracts.dataset import DRIFT_STATUS, load_shopnova_v1  # noqa: E402
from contracts.evaluation_modes import (  # noqa: E402
    EvaluationMode,
    EvaluationModeError,
    assert_modes_not_mixed,
    evaluate_acceptance_readiness,
    evaluate_exploratory_readiness,
    tag_result,
)


def test_assert_modes_not_mixed_rejects_acceptance_grade_on_exploratory() -> None:
    with pytest.raises(EvaluationModeError):
        assert_modes_not_mixed(
            {"mode": "exploratory", "acceptance_grade": True},
            {"mode": "acceptance", "acceptance_grade": False},
        )


def test_assert_modes_not_mixed_allows_parallel_inconclusive() -> None:
    assert_modes_not_mixed(
        {
            "mode": EvaluationMode.EXPLORATORY.value,
            "acceptance_grade": False,
            "exploratory": True,
            "measured": True,
        },
        {
            "mode": EvaluationMode.ACCEPTANCE.value,
            "acceptance_grade": False,
            "status": "INCONCLUSIVE",
            "measured": False,
        },
    )


def test_tag_result_exploratory_never_acceptance_grade() -> None:
    payload = tag_result(
        mode=EvaluationMode.EXPLORATORY,
        measured=True,
        metrics={"coverage": 0.5},
    )
    assert payload["acceptance_grade"] is False
    assert payload["exploratory"] is True
    assert payload["mode"] == "exploratory"


def test_shopnova_acceptance_inconclusive_while_exploratory_allowed() -> None:
    dataset = load_shopnova_v1(_REPO / "data" / "eval" / "datasets" / "shopnova" / "v1")
    assert len(dataset.corpus) == 589
    assert dataset.integrity_status == DRIFT_STATUS

    exp = evaluate_exploratory_readiness(
        dataset, owner_authorized_anonymized_corpus=True
    )
    acc = evaluate_acceptance_readiness(
        dataset,
        eligible_core=0,
        dual_review_capacity=False,
        planning_snapshots_present=False,
        frozen_gt_count=0,
    )
    assert exp.allowed is True
    assert acc.allowed is False
    assert acc.acceptance_inconclusive is True


def test_benchmark_results_do_not_fabricate_precision() -> None:
    spec = importlib.util.spec_from_file_location(
        "regenerate_deliverables_734_modes",
        _SCRIPTS / "regenerate_deliverables.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    exploratory = {
        "exploratory": {
            "mode": "exploratory",
            "acceptance_grade": False,
            "sample_size": 589,
            "mean_relationship_retrieval_coverage": 0.42,
            "tickets_inspected": 589,
            "measurement_scope": "corpus_relationship_retrieval_and_evidence_coverage",
            "limitations": ["proxy"],
            "precision_recall": [],
        },
        "configurations": {
            "A": {"exploratory_executed": True, "status": "EXPLORATORY"},
        },
        "acceptance": {
            "mode": "acceptance",
            "status": "INCONCLUSIVE",
            "acceptance_grade": False,
            "measured": False,
            "eligible_core": 0,
            "precision": None,
            "recall": None,
            "f1": None,
            "thresholds_relaxed": False,
        },
    }
    blockers = module.build_execution_blockers(exploratory)
    benchmarks = module.build_benchmark_results(blockers, exploratory)
    assert benchmarks["modes"]["acceptance"]["status"] == "INCONCLUSIVE"
    assert benchmarks["modes"]["exploratory"]["executed"] is True
    for cid, cfg in benchmarks["configurations"].items():
        assert cfg["precision"] is None
        assert cfg["recall"] is None
        assert cfg["f1"] is None
        assert cfg["acceptance_grade"] is False
        if cid == "A":
            assert cfg["exploratory"] is True
            assert cfg["sample_size"] == 589
