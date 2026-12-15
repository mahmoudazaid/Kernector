#!/usr/bin/env python3
"""Eligibility batch for #734 — synthetic by default; ShopNova gated.

ShopNova corpus processing requires ``--metadata-inspection-permitted``.
Dual-review capacity defaults to false (structural yield only).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
HARNESS_ROOT = Path(__file__).resolve().parents[1]
if str(HARNESS_ROOT) not in sys.path:
    sys.path.insert(0, str(HARNESS_ROOT))

from contracts.eligibility import (  # noqa: E402
    EligibilityBatchError,
    run_eligibility_batch,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tickets",
        type=Path,
        required=True,
        help="JSON list of ticket/candidate objects",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=HARNESS_ROOT / "runs" / "eligibility-latest.json",
        help="Output path for batch result JSON",
    )
    parser.add_argument(
        "--shopnova-corpus",
        action="store_true",
        help="Mark input as ShopNova corpus (requires metadata permission)",
    )
    parser.add_argument(
        "--metadata-inspection-permitted",
        action="store_true",
        help="Owner confirmation that ShopNova metadata inspection is allowed",
    )
    parser.add_argument(
        "--dual-review-capacity",
        action="store_true",
        help="Set only when dual reviewers are assigned",
    )
    parser.add_argument("--floor", type=int, default=30)
    args = parser.parse_args()

    try:
        result = run_eligibility_batch(
            tickets_path=args.tickets,
            metadata_inspection_permitted=args.metadata_inspection_permitted,
            dual_review_capacity=args.dual_review_capacity,
            shopnova_corpus=args.shopnova_corpus,
            floor=args.floor,
        )
    except EligibilityBatchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tickets_path": str(args.tickets),
        "shopnova_corpus": args.shopnova_corpus,
        "metadata_inspection_permitted": args.metadata_inspection_permitted,
        "dual_review_capacity": args.dual_review_capacity,
        "floor": args.floor,
        "total": result.total,
        "structurally_eligible_count": result.structurally_eligible_count,
        "eligible_core_count": result.eligible_core_count,
        "review_gated_count": result.review_gated_count,
        "kill_switch": result.kill_switch,
        "decisions": [
            {
                "source_id": d.source_id,
                "eligible_core": d.eligible_core,
                "reasons": list(d.reasons),
                "blocking_gaps": list(d.blocking_gaps),
            }
            for d in result.decisions
        ],
        "structural": [
            {
                "source_id": s.source_id,
                "structurally_eligible": s.structurally_eligible,
                "review_gated": s.review_gated,
                "structural_gaps": list(s.structural_gaps),
            }
            for s in result.structural
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "total": result.total,
                "structurally_eligible_count": result.structurally_eligible_count,
                "eligible_core_count": result.eligible_core_count,
                "kill_switch": result.kill_switch,
                "out": str(args.out),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
