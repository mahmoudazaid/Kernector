"""t177u diagnostic native Graphify evaluation constraints."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
SPIKE_SCRIPTS = EVAL_ROOT / "spikes" / "734" / "scripts"
if str(SPIKE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SPIKE_SCRIPTS))

from run_t177u_native_graphify_eval import (  # noqa: E402
    graphify_used,
    is_rate_limited,
    official_benchmark_status,
    parse_answer,
    redact,
    score_overlap_metrics,
    session_is_valid,
    predicted_file_pairs,
)

HISTORICAL_DASHBOARD_SHA256 = (
    "0baa1ae7fd0644d4a4520a2a638087a7cc353455152dcfb7a59a6c2a59957309"
)
HISTORY = (
    EVAL_ROOT / "spikes" / "734" / "deliverables" / "733" / "history" / "previous_runs"
)
ACTIVE = EVAL_ROOT / "spikes" / "734" / "deliverables" / "733" / "comparative_dashboard.html"
RUN = EVAL_ROOT / "spikes" / "734" / "deliverables" / "733" / "runs" / "exploratory" / "t177u"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_official_benchmark_is_methodology_inspired() -> None:
    """Official ERPNext reproduction is labeled unavailable."""
    status = official_benchmark_status()
    assert status["official_reproduction"] is False
    assert "methodology-inspired" in status["label"]
    assert status["claimed_scores_are_not_kernector_measurements"] is True


def test_parse_answer_reads_fenced_json() -> None:
    """Agent JSON answers parse without inventing files."""
    payload = parse_answer(
        '```json\n{"answer":"ok","impacted_files":["shopnova/api.py"],'
        '"dependencies":[],"citations":[],"unknown":[]}\n```'
    )
    assert payload["impacted_files"] == ["shopnova/api.py"]


def test_redact_strips_workstation_paths() -> None:
    """Artifacts must not retain workstation home paths."""
    assert "/Users/" not in str(redact("/Users/oie/development/Kernector/foo"))


def test_denied_graphify_bash_is_not_counted_as_use() -> None:
    """A denied Graphify CLI attempt is not treated as Graphify use."""
    denied = [
        {
            "name": "Bash",
            "input": {"command": "graphify query foo --graph graph.json"},
            "denied": True,
            "result_preview": "Permission to use Bash has been denied",
        }
    ]
    executed = [
        {
            "name": "Bash",
            "input": {"command": "graphify query foo --graph graph.json"},
            "denied": False,
            "result_preview": "NODE reservation_counters() [src=shopnova/api.py]",
        }
    ]
    assert graphify_used(denied) is False
    assert graphify_used(executed) is True


def test_empty_impact_gold_stays_unscored() -> None:
    """Empty required-impact gold is unscored rather than treated as a negative."""
    result = score_overlap_metrics(["shopnova/api.py"], [])
    assert result["scored"] is False
    assert result["f1"] is None


def test_file_pair_scoring_strips_symbol_suffixes() -> None:
    """Predicted dependency file pairs ignore ``::symbol`` suffixes."""
    pairs = predicted_file_pairs(
        {
            "dependencies": [
                {
                    "source": "shopnova/public/js/sre_list.js::inject_counter_bar",
                    "kind": "rpc_call",
                    "target": "shopnova/api.py::reservation_counters",
                }
            ]
        }
    )
    assert pairs == ["shopnova/public/js/sre_list.js->shopnova/api.py"]
    scored = score_overlap_metrics(
        pairs, ["shopnova/public/js/sre_list.js->shopnova/api.py"]
    )
    assert scored["f1"] == 1.0


def test_rate_limited_session_is_not_scored() -> None:
    """A Claude usage-limit session is not treated as a completed answer."""
    session = {
        "is_error": True,
        "answer_text": "You've hit your 5-hour limit · resets 6pm (Africa/Cairo)",
        "graphify_used": False,
    }
    assert is_rate_limited(session) is True
    assert session_is_valid("N1", session) is False
    assert session_is_valid("N0", session) is False


def test_archived_historical_dashboard_hash_is_preserved() -> None:
    """The historical canonical dashboard hash remains auditable after archive."""
    matches = list(HISTORY.glob("733-t177u-prearchive-*/comparative_dashboard.html"))
    if not matches:
        return
    assert _sha256(matches[0]) == HISTORICAL_DASHBOARD_SHA256


def test_active_dashboard_is_diagnostic_when_present() -> None:
    """The active dashboard is diagnostic and contains required sections."""
    if not ACTIVE.is_file():
        return
    text = ACTIVE.read_text(encoding="utf-8")
    if "t177u" not in text:
        return
    assert "DIAGNOSTIC" in text
    assert "Not acceptance-grade" in text
    assert "/Users/" not in text
    for tab in (
        "Official Benchmark",
        "Native Graphify vs Agent",
        "Kernector RAG vs RAG+Graphify",
        "Framework Coverage",
        "Case Evidence and Traces",
        "Architecture Recommendations",
    ):
        assert tab in text
    if (RUN / "n1_sessions.json").is_file():
        assert "N1 Graphify" in text or "N1 Graphify-used" in text
