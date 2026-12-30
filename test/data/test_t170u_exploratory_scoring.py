"""t170u prospective scoring adapter and exploratory artifact constraints."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
SPIKE_SCRIPTS = EVAL_ROOT / "spikes" / "734" / "scripts"
if str(SPIKE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SPIKE_SCRIPTS))

from run_t170u_exploratory_comparison import (  # noqa: E402
    normalize_source_path,
    prospective_dependency_gold,
    prospective_impact_gold,
    prospective_retrieval_gold,
    score_prospective_case,
)

DASHBOARD = (
    EVAL_ROOT
    / "spikes"
    / "734"
    / "deliverables"
    / "733"
    / "history"
    / "previous_runs"
    / "733-t177u-prearchive-20261229T161951Z"
    / "comparative_dashboard.html"
)
DASHBOARD_SHA256 = (
    "0baa1ae7fd0644d4a4520a2a638087a7cc353455152dcfb7a59a6c2a59957309"
)
HISTORICAL_EXPLORATORY = (
    EVAL_ROOT / "spikes" / "734" / "deliverables" / "733" / "runs" / "exploratory"
)


def _sha256(path: Path) -> str:
    """Return the SHA-256 hex digest of a file.

    Args:
        path (Path): File to hash.

    Returns:
        str: Lowercase hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_prospective_retrieval_gold_includes_required_supporting_and_tests() -> None:
    """Retrieval gold includes required, supporting, and verified tests."""
    case = {
        "expected_impacts": [{"path": "shopnova/public/js/sre_list.js"}],
        "supporting_evidence": [{"path": "shopnova/api.py"}],
        "expected_tests": [{"path": "frappe/tests/test_document.py"}],
        "possible_impacts": [{"path": "playwright/capture_phase2.py"}],
    }
    assert prospective_retrieval_gold(case) == [
        "shopnova/public/js/sre_list.js",
        "shopnova/api.py",
        "frappe/tests/test_document.py",
    ]


def test_empty_impact_gold_is_unscored_and_retrieval_is_not_impact() -> None:
    """Keep/preserve cases stay unscored on impact even if files were retrieved."""
    case = {
        "expected_impacts": [],
        "supporting_evidence": [{"path": "shopnova/public/js/sre_list.js"}],
        "expected_tests": [],
        "expected_dependencies": [
            {
                "source": "shopnova/hooks.py",
                "kind": "doctype_list_js",
                "target": "shopnova/public/js/sre_list.js",
            }
        ],
    }
    scores = score_prospective_case(
        case,
        predicted_retrieval=["shopnova/public/js/sre_list.js"],
        predicted_dependencies=None,
        predicted_impact=None,
    )
    assert scores["retrieval"]["scored"] is True
    assert scores["end_to_end_impact"]["scored"] is False
    assert scores["end_to_end_impact"]["reason"] == "empty_gold"
    assert scores["dependency_accuracy"]["scored"] is False
    assert scores["dependency_accuracy"]["reason"] == "no_dependency_predictions"


def test_dependency_gold_uses_prospective_kind_edges() -> None:
    """Prospective dependency gold is source->kind->target."""
    case = {
        "expected_dependencies": [
            {
                "source": "shopnova/api.py",
                "kind": "frappe_whitelist",
                "target": "frappe/handler.py",
            }
        ]
    }
    assert prospective_dependency_gold(case) == [
        "shopnova/api.py->frappe_whitelist->frappe/handler.py"
    ]
    assert prospective_impact_gold({"expected_impacts": []}) == []


def test_shopnova_graph_paths_normalize_to_package_relative_gold() -> None:
    """ShopNova graph-root paths map onto Ground Truth package paths."""
    assert (
        normalize_source_path("scripts/seed_phase2.py", repo="shopnova")
        == "shopnova/scripts/seed_phase2.py"
    )
    assert (
        normalize_source_path("shopnova/public/js/sre_list.js", repo="shopnova")
        == "shopnova/public/js/sre_list.js"
    )
    assert (
        normalize_source_path("playwright/capture_phase2.py", repo="shopnova")
        == "playwright/capture_phase2.py"
    )
    assert (
        normalize_source_path(
            "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.json",
            repo="erpnext",
        )
        == "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.json"
    )


def test_historical_dashboard_and_exploratory_runs_stay_pinned() -> None:
    """The canonical dashboard and historical exploratory JSON stay untouched."""
    assert _sha256(DASHBOARD) == DASHBOARD_SHA256
    historical = HISTORICAL_EXPLORATORY / "A.json"
    assert historical.is_file()
    assert not str(historical).endswith("t170u/A.json")
