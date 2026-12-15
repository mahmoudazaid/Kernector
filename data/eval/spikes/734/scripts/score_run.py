#!/usr/bin/env python3
"""Offline score predictions against GT (never auto Technical GO).

All predictions in ``--predictions-dir`` must share one config letter; that
config is written into the Phase 1 report (no silent default to ``A``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


HARNESS_ROOT = Path(__file__).resolve().parents[1]
if str(HARNESS_ROOT) not in sys.path:
    sys.path.insert(0, str(HARNESS_ROOT))

from contracts.ground_truth import validate_ground_truth  # noqa: E402
from contracts.offline_scorer import (  # noqa: E402
    OfflineScorerError,
    build_phase1_report_payload,
    score_cases,
)
from contracts.predictions import validate_prediction  # noqa: E402


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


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
        help="Directory of GT JSON files (same case_id stems)",
    )
    parser.add_argument(
        "--cluster-map",
        type=Path,
        required=True,
        help="JSON object mapping case_id -> cluster_id",
    )
    parser.add_argument(
        "--gt-status",
        default="absent",
        help="Report gt_status (default absent; frozen required for GO path)",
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
    args = parser.parse_args(argv)

    cluster_map = _load_json(args.cluster_map)
    pairs = []
    configs: set[str] = set()
    for pred_path in sorted(args.predictions_dir.glob("*.json")):
        pred = validate_prediction(_load_json(pred_path))
        configs.add(pred.config)
        gt_path = args.ground_truth_dir / pred_path.name
        if not gt_path.is_file():
            gt_path = args.ground_truth_dir / f"{pred.case_id}.json"
        if not gt_path.is_file():
            raise SystemExit(f"missing GT for case {pred.case_id}: {gt_path}")
        gt = validate_ground_truth(_load_json(gt_path))
        cluster_id = cluster_map.get(pred.case_id)
        if cluster_id is None:
            raise SystemExit(f"missing cluster for case {pred.case_id}")
        pairs.append((pred, gt, str(cluster_id)))

    if not pairs:
        raise SystemExit(f"no prediction JSON files in {args.predictions_dir}")
    if len(configs) != 1:
        raise SystemExit(
            "predictions-dir must contain exactly one config; "
            f"found {sorted(configs)}"
        )
    config = next(iter(configs))

    try:
        result = score_cases(
            pairs,
            cluster_key=args.cluster_key,
            config=config,
            gt_status=args.gt_status,
            safety_hard_fail=args.safety_hard_fail,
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
