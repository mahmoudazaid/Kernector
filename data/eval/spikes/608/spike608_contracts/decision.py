"""#608 supplier/adapter decision rule (distinct from #734 product GO)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


RECALL_THRESHOLD = 0.70
DECISION_OUTCOMES = frozenset(
    {"GO", "CONDITIONAL_GO", "NO_GO", "INCONCLUSIVE"}
)


@dataclass(frozen=True)
class DecisionInput:
    """Inputs for the #731 adapter recommendation."""

    graphify_recall: float | None
    baseline_id: str
    n_cases: int
    n_numerator: int
    n_denominator: int
    manifest_frozen: bool
    gt_frozen: bool
    leakage_controls_green: bool
    evidence_correctness_ok: bool
    critical_security_checks_ok: bool
    incomplete_denominators: bool
    matchers_measured_or_proxy_approved: bool = False
    notes: str = ""


@dataclass(frozen=True)
class DecisionResult:
    """Decision for #731 only — never #734 product GO/NO-GO."""

    outcome: str
    recommend_graphify_default: bool
    conditions: tuple[str, ...]
    reasons: tuple[str, ...]
    scope: str = "issue_608_supplier_adapter_for_731"


def decide(inp: DecisionInput) -> DecisionResult:
    """Apply 70% recall gate with unconditional-GO blockers."""
    conditions: list[str] = []
    reasons: list[str] = []

    if not inp.manifest_frozen or not inp.gt_frozen:
        return DecisionResult(
            outcome="INCONCLUSIVE",
            recommend_graphify_default=False,
            conditions=(),
            reasons=("manifest/GT not frozen",),
        )
    if not inp.leakage_controls_green:
        return DecisionResult(
            outcome="INCONCLUSIVE",
            recommend_graphify_default=False,
            conditions=(),
            reasons=("leakage controls not green",),
        )
    if inp.incomplete_denominators or inp.n_denominator <= 0:
        return DecisionResult(
            outcome="INCONCLUSIVE",
            recommend_graphify_default=False,
            conditions=(),
            reasons=("incomplete numerator/denominator",),
        )
    if inp.graphify_recall is None:
        return DecisionResult(
            outcome="INCONCLUSIVE",
            recommend_graphify_default=False,
            conditions=(),
            reasons=("graphify recall not measured",),
        )

    blockers: list[str] = []
    if not inp.critical_security_checks_ok:
        blockers.append("critical seven-check security/permission/write-back not ok")
    if not inp.evidence_correctness_ok:
        blockers.append("evidence correctness systematically failed")
    if not inp.matchers_measured_or_proxy_approved:
        blockers.append(
            "FO proxy only — measure #375 matchers or get owner proxy approval "
            "before recommending Graphify (PROTOCOL §7 / ADR 0022 D3)"
        )

    above = inp.graphify_recall >= RECALL_THRESHOLD
    if above and not blockers:
        return DecisionResult(
            outcome="GO",
            recommend_graphify_default=True,
            conditions=(),
            reasons=(
                f"{inp.baseline_id} recall {inp.graphify_recall:.3f} >= {RECALL_THRESHOLD}",
                f"n={inp.n_cases} sample; not production accuracy proof",
            ),
        )
    if above and blockers:
        conditions.extend(blockers)
        # PROTOCOL §7: do not recommend Graphify while FO is an unapproved proxy.
        recommend = inp.matchers_measured_or_proxy_approved
        return DecisionResult(
            outcome="CONDITIONAL_GO",
            recommend_graphify_default=recommend,
            conditions=tuple(conditions),
            reasons=(
                f"{inp.baseline_id} recall {inp.graphify_recall:.3f} >= {RECALL_THRESHOLD}",
                "unconditional GO blocked",
            ),
        )
    reasons.append(
        f"{inp.baseline_id} recall {inp.graphify_recall:.3f} < {RECALL_THRESHOLD}"
    )
    reasons.append("prefer Sourcegraph or keep #375/#729 matchers")
    if blockers:
        reasons.extend(blockers)
    return DecisionResult(
        outcome="NO_GO",
        recommend_graphify_default=False,
        conditions=(),
        reasons=tuple(reasons),
    )


def decision_to_dict(result: DecisionResult) -> dict[str, Any]:
    """Serialize decision for deliverables (explicitly not #734 product)."""
    return {
        "scope": result.scope,
        "outcome": result.outcome,
        "recommend_graphify_default": result.recommend_graphify_default,
        "conditions": list(result.conditions),
        "reasons": list(result.reasons),
        "not_734_product_decision": True,
    }
