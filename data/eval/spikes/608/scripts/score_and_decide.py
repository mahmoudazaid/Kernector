#!/usr/bin/env python3
"""Score sealed predictions against frozen GT; write #608 decision + #734 handoff."""

from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[5]
CASES = HARNESS / "cases"
PLAN = CASES / "planning_inputs"
GT_DIR = HARNESS / "ground_truth"
PRED = HARNESS / "predictions"
RUNS = HARNESS / "runs"
DELIVERABLES = REPO / "docs" / "spikes" / "608-graphify-evaluation" / "deliverables"

# Gate uses Graphify + filename-overlap (issue #608 / PROTOCOL).
GATE_BASELINE = "G+FO"
SCORED_BASELINES = ["FO", "G", "G+FO"]


def planning_input_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PredictionBindingError(ValueError):
    """Prediction files do not match the current planning inputs / SHAs."""


def critical_security_ok(seven: dict) -> bool:
    """Checks 1–3 must each have a measured yes (PROTOCOL §7 / #608)."""
    by_id: dict[int, list[dict]] = {}
    for rec in seven.get("records") or []:
        by_id.setdefault(int(rec["check_id"]), []).append(rec)
    for check_id in (1, 2, 3):
        records = by_id.get(check_id) or []
        if not any(
            r.get("answer") is True and r.get("availability_status") == "measured"
            for r in records
        ):
            return False
    return True


def write_inconclusive(
    *,
    reasons: list[str],
    report: dict | None = None,
    seven: dict | None = None,
) -> None:
    sys.path.insert(0, str(HARNESS))
    from spike608_contracts.baselines import readiness_payload
    from spike608_contracts.decision import DecisionInput, decide, decision_to_dict

    DELIVERABLES.mkdir(parents=True, exist_ok=True)
    handoff = DELIVERABLES / "handoff_734"
    handoff.mkdir(parents=True, exist_ok=True)

    decision = decide(
        DecisionInput(
            graphify_recall=None,
            baseline_id=GATE_BASELINE,
            n_cases=0,
            n_numerator=0,
            n_denominator=0,
            manifest_frozen=False,
            gt_frozen=False,
            leakage_controls_green=False,
            evidence_correctness_ok=False,
            critical_security_checks_ok=False,
            incomplete_denominators=True,
            matchers_measured_or_proxy_approved=False,
            notes="; ".join(reasons),
        )
    )
    # Force INCONCLUSIVE with explicit review reasons even if decide() only
    # returns the first freeze failure reason.
    from spike608_contracts.decision import DecisionResult

    decision = DecisionResult(
        outcome="INCONCLUSIVE",
        recommend_graphify_default=False,
        conditions=(),
        reasons=tuple(reasons) or decision.reasons,
    )
    decision_dict = decision_to_dict(decision)
    decision_dict["metrics_snapshot"] = (report or {}).get("baselines", {}).get(
        GATE_BASELINE
    )
    decision_dict["sg_status"] = "blocked"
    decision_dict["invalidation_notes"] = reasons

    (DELIVERABLES / "decision.md").write_text(
        "# Decision — #608 (supplier/adapter for #731 only)\n\n"
        f"**Outcome:** {decision.outcome}\n\n"
        f"**Recommend Graphify as default #731 adapter:** "
        f"{decision.recommend_graphify_default}\n\n"
        "## Reasons\n\n"
        + "\n".join(f"- {r}" for r in decision.reasons)
        + "\n\n## Conditions\n\n- (none)\n\n"
        "**Not a #734 product GO/NO-GO.** Prior tip-clone measurements are "
        "invalidated; re-freeze corpus, dual-review GT, and remeasure at "
        "`consumer_pre_sha` before GO/NO_GO.\n",
        encoding="utf-8",
    )
    (DELIVERABLES / "decision.json").write_text(
        json.dumps(decision_dict, indent=2) + "\n", encoding="utf-8"
    )
    if report is not None:
        (DELIVERABLES / "recall_report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    else:
        (DELIVERABLES / "recall_report.json").write_text(
            json.dumps(
                {
                    "status": "invalidated",
                    "gate_baseline": GATE_BASELINE,
                    "reasons": reasons,
                    "baselines": {},
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    readiness = readiness_payload(
        config_b="blocked",
        config_c="blocked",
        blockers=list(reasons),
        graphify_pins={
            "seven_checks": "docs/spikes/608-graphify-evaluation/deliverables/seven_checks.json",
            "status": "inconclusive_pending_remeasure",
            "graphifyy_version": (seven or {}).get("graphifyy_version"),
            "license": "Apache-2.0",
        },
    )
    (handoff / "readiness.json").write_text(
        json.dumps(readiness, indent=2) + "\n", encoding="utf-8"
    )
    (RUNS / "handoff_734_readiness.json").write_text(
        json.dumps(readiness, indent=2) + "\n", encoding="utf-8"
    )
    (handoff / "README.md").write_text(
        "# #734 Config B/C readiness package (from #608)\n\n"
        "Maps **G → Config C**, **G+FO → Config B** "
        "(FO = filename-overlap; #375 matchers not measured).\n\n"
        "Does **not** declare #734 product GO/NO-GO.\n\n"
        f"- config_b: `{readiness['config_b']}`\n"
        f"- config_c: `{readiness['config_c']}`\n"
        f"- blockers: {readiness['blockers']}\n",
        encoding="utf-8",
    )
    (handoff / "scores.json").write_text(
        json.dumps(
            {
                "status": "invalidated",
                "gate_baseline": GATE_BASELINE,
                "reasons": reasons,
                "declares_734_product_decision": False,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"decision": "INCONCLUSIVE", "reasons": reasons}, indent=2))


def main() -> int:
    sys.path.insert(0, str(HARNESS))
    from spike608_contracts.baselines import readiness_payload
    from spike608_contracts.decision import DecisionInput, decide, decision_to_dict
    from spike608_contracts.ground_truth import all_gt_paths, validate_ground_truth
    from spike608_contracts.manifest import (
        ManifestError,
        assert_can_score,
        load_manifest,
        manifest_sha256,
    )
    from spike608_contracts.scoring import _wilson_interval, aggregate_recall, score_paths

    seven_path = DELIVERABLES / "seven_checks.json"
    seven = json.loads(seven_path.read_text(encoding="utf-8")) if seven_path.exists() else {}

    pins = {}
    bp = RUNS / "baseline_pins.json"
    if bp.exists():
        pins = json.loads(bp.read_text(encoding="utf-8"))
    leakage_ok = bool(pins.get("leakage_controls_green"))

    try:
        manifest = load_manifest(CASES / "manifest.json")
        gt_index = json.loads((GT_DIR / "index.json").read_text(encoding="utf-8"))
        expected_manifest_sha = manifest_sha256(manifest.raw)
        index_sha = str(gt_index.get("manifest_sha256") or "")
        if index_sha != expected_manifest_sha:
            raise ManifestError(
                f"cannot score: GT index manifest_sha256={index_sha!r} "
                f"!= current manifest {expected_manifest_sha!r}"
            )
        per_case_frozen = all(
            validate_ground_truth(
                json.loads((GT_DIR / f"{c.case_id}.json").read_text(encoding="utf-8"))
            ).status
            == "frozen"
            for c in manifest.eligible_cases
        )
        gt_frozen = gt_index.get("status") == "frozen" and per_case_frozen
        assert_can_score(manifest=manifest, gt_frozen=gt_frozen)
    except (ManifestError, FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        write_inconclusive(
            reasons=[
                f"cannot score: {exc}",
                "corpus/GT must be frozen with dual human review before GO/NO_GO",
                "remeasure Graphify at consumer_pre_sha after harness fixes",
            ],
            seven=seven,
        )
        return 0

    if not leakage_ok:
        write_inconclusive(
            reasons=[
                "leakage_controls_green is false — graphs must match consumer_pre_sha",
                "prior tip-clone Graphify results are invalidated",
            ],
            seven=seven,
        )
        return 0

    try:
        for case in manifest.eligible_cases:
            plan_path = PLAN / f"{case.case_id}.json"
            planning = json.loads(plan_path.read_text(encoding="utf-8"))
            expected_hash = planning_input_sha256(plan_path)
            expected_sha = str(planning.get("consumer_pre_sha") or "")
            for baseline_id in SCORED_BASELINES:
                pred_path = PRED / baseline_id / f"{case.case_id}.json"
                if not pred_path.exists():
                    raise PredictionBindingError(
                        f"missing prediction {baseline_id}/{case.case_id}.json"
                    )
                pred = json.loads(pred_path.read_text(encoding="utf-8"))
                got_hash = str(pred.get("planning_input_hash") or "")
                if got_hash != expected_hash:
                    raise PredictionBindingError(
                        f"{baseline_id}/{case.case_id}: planning_input_hash "
                        f"{got_hash!r} != current planning {expected_hash!r}"
                    )
                got_graph = pred.get("graph_sha")
                # FO may omit graph_sha; G / G+FO must pin consumer_pre_sha.
                if baseline_id in {"G", "G+FO"}:
                    if got_graph != expected_sha:
                        raise PredictionBindingError(
                            f"{baseline_id}/{case.case_id}: graph_sha "
                            f"{got_graph!r} != consumer_pre_sha {expected_sha!r}"
                        )
                elif got_graph not in (None, "", expected_sha):
                    raise PredictionBindingError(
                        f"{baseline_id}/{case.case_id}: graph_sha "
                        f"{got_graph!r} != consumer_pre_sha {expected_sha!r}"
                    )
    except (
        PredictionBindingError,
        FileNotFoundError,
        json.JSONDecodeError,
        KeyError,
    ) as exc:
        write_inconclusive(
            reasons=[
                f"cannot score: prediction binding failed: {exc}",
                "re-run baselines after re-sampling; stale predictions must not score",
            ],
            seven=seven,
        )
        return 0

    DELIVERABLES.mkdir(parents=True, exist_ok=True)
    handoff = DELIVERABLES / "handoff_734"
    handoff.mkdir(parents=True, exist_ok=True)

    report: dict = {
        "n_cases": len(manifest.eligible_cases),
        "manifest_sha256": manifest_sha256(manifest.raw),
        "gate_baseline": GATE_BASELINE,
        "baselines": {},
        "statistical_limitations": (
            "n=20 is a spike sample, not statistically proven production accuracy; "
            "do not equate ≥70% observed with #715 gold-set production gates. "
            "FO is filename-overlap only; #375 matchers were not measured."
        ),
    }

    gate_recall = None
    gate_num = gate_den = 0
    evidence_ok = True

    for baseline_id in SCORED_BASELINES:
        case_scores = []
        per_pair: dict[str, list] = defaultdict(list)
        coverage = 0
        abstentions = 0
        file_scores = []
        test_scores = []

        for case in manifest.eligible_cases:
            gt_raw = json.loads(
                (GT_DIR / f"{case.case_id}.json").read_text(encoding="utf-8")
            )
            gt = validate_ground_truth(gt_raw)
            pred_path = PRED / baseline_id / f"{case.case_id}.json"
            pred = json.loads(pred_path.read_text(encoding="utf-8"))
            predicted = pred.get("predicted_paths") or []
            if pred.get("abstained") or not predicted:
                abstentions += 1
            else:
                coverage += 1

            gt_all = list(all_gt_paths(gt))
            score = score_paths(predicted, gt_all, k=10)
            case_scores.append(score)
            per_pair[case.pair_id].append(score)

            file_scores.append(score_paths(predicted, list(gt.affected_files), k=10))
            test_scores.append(score_paths(predicted, list(gt.affected_tests), k=10))

            idx = CASES / "prechange_indexes" / f"{case.case_id}.json"
            if idx.exists():
                allowed = set(json.loads(idx.read_text())["paths"])
                if any(p not in allowed for p in predicted):
                    evidence_ok = False

        micro, num, den = aggregate_recall(case_scores)
        file_micro, _, _ = aggregate_recall(
            [s for s in file_scores if s.n_ground_truth > 0]
        )
        test_micro, _, _ = aggregate_recall(
            [s for s in test_scores if s.n_ground_truth > 0]
        )

        pair_metrics = {}
        for pair_id, scores in per_pair.items():
            r, n, d = aggregate_recall(scores)
            pair_metrics[pair_id] = {
                "recall": r,
                "numerator": n,
                "denominator": d,
                "n_cases": len(scores),
            }

        lo, hi = _wilson_interval(num, den)
        entry = {
            "recall": micro,
            "numerator": num,
            "denominator": den,
            "file_recall": file_micro,
            "test_recall": test_micro,
            "coverage": coverage / len(manifest.eligible_cases),
            "abstention_rate": abstentions / len(manifest.eligible_cases),
            "precision_macro_mean": (
                sum(s.precision for s in case_scores if s.precision is not None)
                / max(1, sum(1 for s in case_scores if s.precision is not None))
            ),
            "precision_at_10_mean": (
                sum(
                    s.precision_at_k
                    for s in case_scores
                    if s.precision_at_k is not None
                )
                / max(1, sum(1 for s in case_scores if s.precision_at_k is not None))
            ),
            "per_pair": pair_metrics,
            "recall_ci_95": {"lower": lo, "upper": hi},
        }

        report["baselines"][baseline_id] = entry
        if baseline_id == GATE_BASELINE:
            gate_recall = micro
            gate_num, gate_den = num, den

    security_ok = critical_security_ok(seven)

    decision = decide(
        DecisionInput(
            graphify_recall=gate_recall,
            baseline_id=GATE_BASELINE,
            n_cases=len(manifest.eligible_cases),
            n_numerator=gate_num,
            n_denominator=gate_den,
            manifest_frozen=True,
            gt_frozen=True,
            leakage_controls_green=leakage_ok,
            evidence_correctness_ok=evidence_ok,
            critical_security_checks_ok=security_ok,
            incomplete_denominators=gate_den <= 0,
            # FO ≠ #375 matchers; owner must approve proxy or measure matchers.
            matchers_measured_or_proxy_approved=False,
        )
    )
    decision_dict = decision_to_dict(decision)
    decision_dict["metrics_snapshot"] = report["baselines"].get(GATE_BASELINE)
    decision_dict["sg_status"] = "blocked"
    decision_dict["critical_security_checks_ok"] = security_ok

    (DELIVERABLES / "decision.md").write_text(
        "# Decision — #608 (supplier/adapter for #731 only)\n\n"
        f"**Outcome:** {decision.outcome}\n\n"
        f"**Recommend Graphify as default #731 adapter:** "
        f"{decision.recommend_graphify_default}\n\n"
        f"**Gate baseline:** `{GATE_BASELINE}`\n\n"
        "## Reasons\n\n"
        + "\n".join(f"- {r}" for r in decision.reasons)
        + "\n\n## Conditions\n\n"
        + (
            "\n".join(f"- {c}" for c in decision.conditions)
            if decision.conditions
            else "- (none)"
        )
        + "\n\n**Not a #734 product GO/NO-GO.**\n",
        encoding="utf-8",
    )
    (DELIVERABLES / "decision.json").write_text(
        json.dumps(decision_dict, indent=2) + "\n", encoding="utf-8"
    )
    (DELIVERABLES / "recall_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )

    g_entry = report["baselines"].get("G") or {}
    gm = report["baselines"].get("G+FO") or {}

    def cfg_status(entry: dict) -> str:
        if not entry or entry.get("recall") is None:
            return "blocked"
        if entry.get("coverage", 0) <= 0:
            return "blocked"
        if entry["recall"] >= 0.5:
            return "ready"
        return "partial"

    portable_pins = {
        "baselines_run": pins.get("baselines_run"),
        "sourcegraph": "blocked",
        "leakage_controls_green": pins.get("leakage_controls_green"),
        "graphify_graphs_present": {
            k: bool((v or {}).get("graph_path"))
            for k, v in (pins.get("graphify_graphs") or {}).items()
        },
        "timings_sec_mean": pins.get("timings_sec_mean"),
        "note": pins.get("note"),
        "graphify_commit": "27692ddcecec0e183315329e8f418a7c1ff62244",
    }
    readiness = readiness_payload(
        config_b=cfg_status(gm),
        config_c=cfg_status(g_entry),
        blockers=["sourcegraph_not_measured"]
        + (
            ["graphify_assist_recall_below_70"]
            if (gate_recall is not None and gate_recall < 0.70)
            else []
        )
        + ([] if security_ok else ["critical_security_checks_not_measured_yes"]),
        graphify_pins={
            "seven_checks": "docs/spikes/608-graphify-evaluation/deliverables/seven_checks.json",
            "baseline_pins": portable_pins,
            "graphifyy_version": seven.get("graphifyy_version"),
            "license": "Apache-2.0",
        },
    )
    (handoff / "readiness.json").write_text(
        json.dumps(readiness, indent=2) + "\n", encoding="utf-8"
    )
    (RUNS / "handoff_734_readiness.json").write_text(
        json.dumps(readiness, indent=2) + "\n", encoding="utf-8"
    )
    (handoff / "README.md").write_text(
        "# #734 Config B/C readiness package (from #608)\n\n"
        "Maps **G → Config C**, **G+FO → Config B** "
        "(FO = filename-overlap; #375 matchers not measured).\n\n"
        "Does **not** declare #734 product GO/NO-GO.\n\n"
        f"- config_b: `{readiness['config_b']}`\n"
        f"- config_c: `{readiness['config_c']}`\n"
        f"- blockers: {readiness['blockers']}\n",
        encoding="utf-8",
    )
    (handoff / "scores.json").write_text(
        json.dumps(
            {
                "G": report["baselines"].get("G"),
                "G+FO": report["baselines"].get("G+FO"),
                "FO": report["baselines"].get("FO"),
                "gate_baseline": GATE_BASELINE,
                "declares_734_product_decision": False,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        json.dumps(
            {
                "decision": decision.outcome,
                "gate_baseline": GATE_BASELINE,
                "gate_recall": gate_recall,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
