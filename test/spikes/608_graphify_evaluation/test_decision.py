"""Seam 4: 70% gate + unconditional-GO blockers."""

from __future__ import annotations

import json
from pathlib import Path

from spike608_contracts.decision import DecisionInput, decide

REPO = Path(__file__).resolve().parents[3]


def _base(**overrides) -> DecisionInput:
    data = dict(
        graphify_recall=0.75,
        baseline_id="G+FO",
        n_cases=20,
        n_numerator=15,
        n_denominator=20,
        manifest_frozen=True,
        gt_frozen=True,
        leakage_controls_green=True,
        evidence_correctness_ok=True,
        critical_security_checks_ok=True,
        incomplete_denominators=False,
    )
    data.update(overrides)
    return DecisionInput(**data)


def test_go_when_recall_above_threshold_and_no_blockers() -> None:
    result = decide(_base(matchers_measured_or_proxy_approved=True))
    assert result.outcome == "GO"
    assert result.recommend_graphify_default is True
    assert result.scope == "issue_608_supplier_adapter_for_731"


def test_conditional_go_without_matcher_gate_does_not_recommend() -> None:
    result = decide(_base(matchers_measured_or_proxy_approved=False))
    assert result.outcome == "CONDITIONAL_GO"
    assert result.recommend_graphify_default is False
    assert any("FO proxy" in c or "matchers" in c.lower() for c in result.conditions)


def test_never_unconditional_go_when_security_checks_fail() -> None:
    result = decide(
        _base(
            critical_security_checks_ok=False,
            matchers_measured_or_proxy_approved=True,
        )
    )
    assert result.outcome == "CONDITIONAL_GO"
    assert result.conditions


def test_no_go_below_threshold() -> None:
    result = decide(_base(graphify_recall=0.5, matchers_measured_or_proxy_approved=True))
    assert result.outcome == "NO_GO"
    assert result.recommend_graphify_default is False


def test_inconclusive_when_manifest_not_frozen() -> None:
    result = decide(_base(manifest_frozen=False, matchers_measured_or_proxy_approved=True))
    assert result.outcome == "INCONCLUSIVE"


def test_committed_seven_checks_fail_critical_security_gate() -> None:
    """Checks 1–3 in the committed matrix are not measured yes → no unconditional GO."""
    import importlib.util

    script = (
        REPO
        / "data"
        / "eval"
        / "spikes"
        / "608"
        / "scripts"
        / "score_and_decide.py"
    )
    spec = importlib.util.spec_from_file_location("score_and_decide_608", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    seven_path = (
        REPO
        / "docs"
        / "spikes"
        / "608-graphify-evaluation"
        / "deliverables"
        / "seven_checks.json"
    )
    seven = json.loads(seven_path.read_text(encoding="utf-8"))
    assert mod.critical_security_ok(seven) is False

    result = decide(
        _base(
            critical_security_checks_ok=False,
            graphify_recall=0.75,
            matchers_measured_or_proxy_approved=True,
        )
    )
    assert result.outcome == "CONDITIONAL_GO"
