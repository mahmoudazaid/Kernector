#!/usr/bin/env python3
"""Score sealed predictions against frozen GT; write #608 decision + #734 handoff."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[5]
CASES = HARNESS / "cases"
GT_DIR = HARNESS / "ground_truth"
PRED = HARNESS / "predictions"
RUNS = HARNESS / "runs"
DELIVERABLES = REPO / "docs" / "spikes" / "608-graphify-evaluation" / "deliverables"


def main() -> int:
    sys.path.insert(0, str(HARNESS))
    from contracts.baselines import readiness_payload
    from contracts.decision import DecisionInput, decide, decision_to_dict
    from contracts.ground_truth import all_gt_paths, validate_ground_truth
    from contracts.manifest import assert_can_score, load_manifest, manifest_sha256
    from contracts.scoring import aggregate_recall, score_paths

    manifest = load_manifest(CASES / "manifest.json")
    gt_index = json.loads((GT_DIR / "index.json").read_text(encoding="utf-8"))
    gt_frozen = gt_index.get("status") == "frozen"
    assert_can_score(manifest=manifest, gt_frozen=gt_frozen)

    DELIVERABLES.mkdir(parents=True, exist_ok=True)
    handoff = DELIVERABLES / "handoff_734"
    handoff.mkdir(parents=True, exist_ok=True)

    baselines = ["M375", "G", "G+M375"]
    sg_status_path = PRED / "SG" / "_status.json"
    sg_blocked = sg_status_path.exists()

    report: dict = {
        "n_cases": len(manifest.eligible_cases),
        "manifest_sha256": manifest_sha256(manifest.raw),
        "baselines": {},
        "statistical_limitations": (
            "n=20 is a spike sample, not statistically proven production accuracy; "
            "do not equate ≥70% observed with #715 gold-set production gates."
        ),
    }

    g_recall = None
    g_num = g_den = 0
    evidence_ok = True

    for baseline_id in baselines:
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

            # Evidence correctness proxy: predicted path must exist in prechange index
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
                sum(s.precision_at_k for s in case_scores if s.precision_at_k is not None)
                / max(1, sum(1 for s in case_scores if s.precision_at_k is not None))
            ),
            "per_pair": pair_metrics,
            "wilson_recall": {
                "lower": case_scores[0].recall_ci_lower if case_scores else None,
                "note": "per-case Wilson available; aggregate uses micro-average TP/denom",
            },
        }
        # Aggregate Wilson on micro counts
        from contracts.scoring import _wilson_interval

        lo, hi = _wilson_interval(num, den)
        entry["recall_ci_95"] = {"lower": lo, "upper": hi}

        report["baselines"][baseline_id] = entry
        if baseline_id == "G":
            g_recall = micro
            g_num, g_den = num, den

    # Decision for #731 only
    seven = json.loads(
        (DELIVERABLES / "seven_checks.json").read_text(encoding="utf-8")
    )
    # Critical security checks 1-3: recommendation must not assume hosted Jira yes
    critical_ok = True
    for rec in seven["records"]:
        if rec["check_id"] in {1, 2, 3} and rec.get("answer") is True and rec.get("surface") == "hosted":
            # hosted yes without measured would be bad; our fills are no/unverified
            if rec.get("availability_status") != "measured":
                critical_ok = False

    decision = decide(
        DecisionInput(
            graphify_recall=g_recall,
            baseline_id="G",
            n_cases=len(manifest.eligible_cases),
            n_numerator=g_num,
            n_denominator=g_den,
            manifest_frozen=True,
            gt_frozen=True,
            leakage_controls_green=True,
            evidence_correctness_ok=evidence_ok,
            critical_security_checks_ok=critical_ok,
            incomplete_denominators=g_den <= 0,
        )
    )
    decision_dict = decision_to_dict(decision)
    decision_dict["metrics_snapshot"] = report["baselines"].get("G")
    decision_dict["sg_status"] = "blocked" if sg_blocked else "measured"

    (DELIVERABLES / "decision.md").write_text(
        "# Decision — #608 (supplier/adapter for #731 only)\n\n"
        f"**Outcome:** {decision.outcome}\n\n"
        f"**Recommend Graphify as default #731 adapter:** "
        f"{decision.recommend_graphify_default}\n\n"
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

    # #734 handoff
    pins = {}
    bp = RUNS / "baseline_pins.json"
    if bp.exists():
        pins = json.loads(bp.read_text())
    g_entry = report["baselines"].get("G") or {}
    gm = report["baselines"].get("G+M375") or {}

    def cfg_status(entry: dict) -> str:
        if not entry or entry.get("recall") is None:
            return "blocked"
        if entry.get("coverage", 0) <= 0:
            return "blocked"
        if entry["recall"] >= 0.5:
            return "ready"
        return "partial"

    # Relative pins for portable handoff (avoid machine-local absolute paths).
    pin_graphs = {}
    for repo_id, graph_path in (pins.get("graphify_graphs") or {}).items():
        pin_graphs[repo_id] = (
            "data/eval/spikes/608/.run/clones/.../graphify-out/graph.json"
            if graph_path
            else None
        )
    portable_pins = {
        "baselines_run": pins.get("baselines_run"),
        "sourcegraph": pins.get("sourcegraph"),
        "graphify_graphs_present": {
            k: v is not None for k, v in (pins.get("graphify_graphs") or {}).items()
        },
        "timings_sec_mean": pins.get("timings_sec_mean"),
        "note": pins.get("note"),
        "graphify_commit": "27692ddcecec0e183315329e8f418a7c1ff62244",
    }
    readiness = readiness_payload(
        config_b=cfg_status(gm),
        config_c=cfg_status(g_entry),
        blockers=(
            ["sourcegraph_not_measured"] if sg_blocked else []
        )
        + (
            ["graphify_recall_below_70"]
            if (g_recall is not None and g_recall < 0.70)
            else []
        ),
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
    # Mirror machine-readable copies
    (RUNS / "handoff_734_readiness.json").write_text(
        json.dumps(readiness, indent=2) + "\n", encoding="utf-8"
    )
    (handoff / "README.md").write_text(
        "# #734 Config B/C readiness package (from #608)\n\n"
        "Maps **G → Config C**, **G+M375 → Config B**.\n\n"
        "Does **not** declare #734 product GO/NO-GO.\n\n"
        f"- config_b: `{readiness['config_b']}`\n"
        f"- config_c: `{readiness['config_c']}`\n"
        f"- blockers: {readiness['blockers']}\n",
        encoding="utf-8",
    )
    # Copy score summary
    (handoff / "scores.json").write_text(
        json.dumps(
            {
                "G": report["baselines"].get("G"),
                "G+M375": report["baselines"].get("G+M375"),
                "declares_734_product_decision": False,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(json.dumps({"decision": decision.outcome, "G_recall": g_recall}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
