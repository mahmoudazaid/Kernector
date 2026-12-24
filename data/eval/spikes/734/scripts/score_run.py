#!/usr/bin/env python3
"""Offline score predictions against GT (never auto Technical GO).

Matches predictions to GT by ``case_id`` only. Missing predictions become
synthetic abstain-all FN rows. Frozen case set requires cluster_map keys to
equal the GT case set. ``gt_status`` is the least-advanced status among loaded
GT records. ``citations_valid: false`` forces ``safety_hard_fail``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


HARNESS_ROOT = Path(__file__).resolve().parents[1]
if str(HARNESS_ROOT) not in sys.path:
    sys.path.insert(0, str(HARNESS_ROOT))

from contracts.cases import CORE_DIMENSIONS  # noqa: E402
from contracts.ground_truth import (  # noqa: E402
    ALLOWED_GT_STATUS,
    validate_ground_truth,
)
from contracts.offline_scorer import (  # noqa: E402
    OfflineScorerError,
    build_phase1_report_payload,
    score_cases,
)
from contracts.predictions import validate_prediction  # noqa: E402


_STATUS_RANK = {"draft": 0, "dual_reviewed": 1, "frozen": 2}


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _least_advanced_status(statuses: set[str]) -> str:
    if not statuses:
        return "absent"
    return min(statuses, key=lambda s: _STATUS_RANK.get(s, -1))


def _synthetic_missing_prediction(*, case_id: str, config: str) -> dict:
    return {
        "case_id": case_id,
        "config": config,
        "adapter_version": "missing",
        "pins": {"config": config},
        "impacts": [],
        "abstained_dimensions": list(CORE_DIMENSIONS),
        "unsupported_dimensions": [],
        "no_impact": False,
        "product_gaps": ["missing_prediction"],
        "citations_valid": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--predictions-dir",
        type=Path,
        required=True,
        help="Directory of prediction JSON files (single config only)",
    )
    parser.add_argument(
        "--ground-truth-dir",
        type=Path,
        required=True,
        help="Directory of GT JSON files (matched by case_id)",
    )
    parser.add_argument(
        "--cluster-map",
        type=Path,
        required=True,
        help="JSON object mapping case_id -> cluster_id",
    )
    parser.add_argument(
        "--gt-status",
        default=None,
        help=(
            "Optional ceiling label; report uses least-advanced status among "
            "loaded GT records (never invents frozen)"
        ),
    )
    parser.add_argument(
        "--cluster-key",
        default="epic",
        help="Frozen cluster key name recorded in the report",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Write Phase 1 report JSON here",
    )
    parser.add_argument(
        "--safety-hard-fail",
        action="store_true",
        help="Mark safety_hard_fail in the report",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Required when predictions-dir is empty but GT cases exist",
    )
    args = parser.parse_args(argv)

    cluster_map = _load_json(args.cluster_map)
    if not isinstance(cluster_map, dict):
        raise SystemExit("cluster-map must be a JSON object")

    gt_by_id: dict[str, object] = {}
    gt_statuses: set[str] = set()
    for gt_path in sorted(args.ground_truth_dir.glob("*.json")):
        raw = _load_json(gt_path)
        gt = validate_ground_truth(raw)
        if gt.case_id in gt_by_id:
            raise SystemExit(f"duplicate GT case_id: {gt.case_id}")
        if gt_path.stem != gt.case_id:
            raise SystemExit(
                f"GT filename stem {gt_path.stem!r} must equal case_id "
                f"{gt.case_id!r}"
            )
        gt_by_id[gt.case_id] = gt
        gt_statuses.add(gt.status)

    if not gt_by_id:
        raise SystemExit(f"no ground-truth JSON files in {args.ground_truth_dir}")

    pred_by_id: dict[str, object] = {}
    configs: set[str] = set()
    variants: set[str | None] = set()
    citation_failures = False
    for pred_path in sorted(args.predictions_dir.glob("*.json")):
        raw = _load_json(pred_path)
        pred = validate_prediction(raw)
        if pred.case_id in pred_by_id:
            raise SystemExit(f"duplicate prediction case_id: {pred.case_id}")
        if pred_path.stem != pred.case_id:
            raise SystemExit(
                f"prediction filename stem {pred_path.stem!r} must equal "
                f"case_id {pred.case_id!r}"
            )
        configs.add(pred.config)
        pin_variant = pred.pins.get("variant")
        if pin_variant is None or pin_variant == "":
            variants.add(None)
        else:
            variants.add(str(pin_variant))
        # Missing key → hard fail. False → hard fail. None (N/A) and True → OK.
        if "citations_valid" not in raw or raw.get("citations_valid") is False:
            citation_failures = True
        pred_by_id[pred.case_id] = pred

    if configs and len(configs) != 1:
        raise SystemExit(
            "predictions-dir must contain exactly one config; "
            f"found {sorted(configs)}"
        )
    if configs:
        config = next(iter(configs))
    elif args.config:
        config = str(args.config)
    else:
        raise SystemExit(
            "no predictions found; pass --config to score missing cases as FN"
        )

    if variants and len(variants) != 1:
        raise SystemExit(
            "predictions-dir must contain exactly one variant; "
            f"found {sorted(repr(v) for v in variants)}"
        )
    variant = next(iter(variants)) if variants else None

    gt_case_ids = set(gt_by_id)
    cluster_case_ids = {str(k) for k in cluster_map}
    if cluster_case_ids != gt_case_ids:
        missing_cluster = sorted(gt_case_ids - cluster_case_ids)
        extra_cluster = sorted(cluster_case_ids - gt_case_ids)
        raise SystemExit(
            "frozen case set mismatch between GT and cluster-map; "
            f"missing_from_cluster={missing_cluster}; "
            f"extra_in_cluster={extra_cluster}"
        )
    unknown_preds = sorted(set(pred_by_id) - gt_case_ids)
    if unknown_preds:
        raise SystemExit(
            "predictions for unknown case_ids (not in ground-truth set): "
            f"{unknown_preds}"
        )

    pairs = []
    for case_id in sorted(gt_case_ids):
        gt = gt_by_id[case_id]
        pred = pred_by_id.get(case_id)
        if pred is None:
            pred = validate_prediction(
                _synthetic_missing_prediction(case_id=case_id, config=config)
            )
            citation_failures = True
        cluster_id = cluster_map.get(case_id)
        if cluster_id is None:
            raise SystemExit(f"missing cluster for case {case_id}")
        pairs.append((pred, gt, str(cluster_id)))

    derived_status = _least_advanced_status(gt_statuses)
    if derived_status != "frozen":
        raise SystemExit(
            "Precision/Recall/F1 require frozen dual-reviewed ground truth; "
            f"least-advanced GT status is {derived_status!r}"
        )
    if args.gt_status is not None:
        flag_status = str(args.gt_status)
        if flag_status not in ALLOWED_GT_STATUS and flag_status != "absent":
            raise SystemExit(f"invalid --gt-status: {flag_status!r}")
        # Flag may only lower (or match) derived status; never invent frozen.
        if flag_status == "absent":
            gt_status = "absent"
        elif _STATUS_RANK.get(flag_status, -1) > _STATUS_RANK.get(
            derived_status, -1
        ):
            raise SystemExit(
                f"--gt-status {flag_status!r} exceeds least-advanced loaded "
                f"GT status {derived_status!r}"
            )
        else:
            gt_status = flag_status
    else:
        gt_status = derived_status

    if gt_status != "frozen":
        raise SystemExit(
            "Precision/Recall/F1 require frozen dual-reviewed ground truth; "
            f"effective GT status is {gt_status!r}"
        )

    safety_hard_fail = bool(args.safety_hard_fail or citation_failures)

    try:
        result = score_cases(
            pairs,
            cluster_key=args.cluster_key,
            config=config,
            variant=variant,
            gt_status=gt_status,
            safety_hard_fail=safety_hard_fail,
        )
    except OfflineScorerError as exc:
        raise SystemExit(str(exc)) from exc
    payload = build_phase1_report_payload(result)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {args.output} technical_status={result.technical_status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
