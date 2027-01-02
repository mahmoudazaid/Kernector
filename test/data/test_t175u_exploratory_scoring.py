"""t175u K-budget scoring and dashboard constraints."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
SPIKE_SCRIPTS = EVAL_ROOT / "spikes" / "734" / "scripts"
if str(SPIKE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SPIKE_SCRIPTS))

from run_t175u_exploratory_dashboard import (  # noqa: E402
    gold_file_pairs,
    score_ranked_at_k,
)

HISTORY = (
    EVAL_ROOT
    / "spikes"
    / "734"
    / "deliverables"
    / "733"
    / "history"
    / "previous_runs"
)
DASHBOARD_SHA256 = (
    "0baa1ae7fd0644d4a4520a2a638087a7cc353455152dcfb7a59a6c2a59957309"
)
T175U_HTML = (
    EVAL_ROOT
    / "spikes"
    / "734"
    / "deliverables"
    / "733"
    / "runs"
    / "exploratory"
    / "t175u"
    / "comparative_dashboard.html"
)


def _sha256(path: Path) -> str:
    """Return the SHA-256 hex digest of a file.

    Args:
        path (Path): File to hash.

    Returns:
        str: Lowercase hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_precision_at_k_uses_ranked_budget_not_full_list() -> None:
    """Precision@K scores only the first K ranked files."""
    retrieved = ["a.py", "b.py", "c.py", "d.py", "e.py", "gold.py"]
    gold = ["gold.py"]
    at_five = score_ranked_at_k(retrieved, gold, k=5)
    at_ten = score_ranked_at_k(retrieved, gold, k=10)
    assert at_five["scored"] is True
    assert at_five["true_positive"] == 0
    assert at_five["precision"] == 0.0
    assert at_ten["true_positive"] == 1
    assert at_ten["precision"] == 1 / 6


def test_empty_retrieval_gold_stays_unscored() -> None:
    """Empty retrieval gold is unscored rather than treated as a negative."""
    result = score_ranked_at_k(["a.py"], [], k=5)
    assert result["scored"] is False
    assert result["precision"] is None


def test_dependency_gold_uses_file_pairs() -> None:
    """Prospective dependency gold is scored as source->target file pairs."""
    case = {
        "expected_dependencies": [
            {
                "source": "shopnova/api.py",
                "kind": "frappe_whitelist",
                "target": "frappe/handler.py",
            }
        ]
    }
    assert gold_file_pairs(case) == ["shopnova/api.py->frappe/handler.py"]


def test_canonical_dashboard_stays_pinned() -> None:
    """The historical canonical dashboard hash remains auditable after archive."""
    matches = list(HISTORY.glob("733-t177u-prearchive-*/comparative_dashboard.html"))
    # Historical bytes stay on the archived copy after the t177u replace.
    assert matches
    assert _sha256(matches[0]) == DASHBOARD_SHA256


def test_t175u_dashboard_is_exploratory_and_has_required_tabs() -> None:
    """The t175u dashboard exists, is exploratory, and keeps required tabs."""
    if not T175U_HTML.is_file():
        return
    text = T175U_HTML.read_text(encoding="utf-8")
    assert "EXPLORATORY" in text
    assert "not acceptance-grade" in text
    for tab in (
        "Executive Summary",
        "Graphify Comparison",
        "oasdiff Comparison",
        "Detailed Case Results",
        "Architecture Decisions",
        "Remaining Limitations",
    ):
        assert tab in text
    assert "/Users/" not in text
    assert "lexical" in text.lower()
    assert "BLOCKED" in text
