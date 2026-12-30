#!/usr/bin/env python3
"""Eligibility batch for #734 — ShopNova by default unless synthetic.

ShopNova corpus processing (path/hash or default) requires
``--metadata-inspection-permitted``. Pass ``--synthetic-corpus`` only for
explicitly synthetic fixtures. Dual-review capacity defaults to false.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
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


def _git_commit_sha() -> str:
    try:
        return (
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=REPO_ROOT,
                stderr=subprocess.DEVNULL,
            )
            .decode()
            .strip()
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _working_tree_dirty() -> bool:
    try:
        porcelain = subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=REPO_ROOT,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return True
    return bool(porcelain.strip())


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _looks_like_shopnova(path: Path) -> bool:
    text = str(path.resolve()).lower()
    return "shopnova" in text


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
        help="Force ShopNova corpus marking (default unless --synthetic-corpus)",
    )
    parser.add_argument(
        "--synthetic-corpus",
        action="store_true",
        help="Treat input as synthetic (opts out of ShopNova permission gate)",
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

    if args.synthetic_corpus and args.shopnova_corpus:
        print(
            "error: --synthetic-corpus and --shopnova-corpus are mutually exclusive",
            file=sys.stderr,
        )
        return 2

    path_looks_shopnova = _looks_like_shopnova(args.tickets)
    if args.synthetic_corpus:
        if path_looks_shopnova:
            print(
                "error: --synthetic-corpus refused for ShopNova-looking path",
                file=sys.stderr,
            )
            return 2
        shopnova_corpus = False
    else:
        # Default ShopNova unless explicitly synthetic.
        shopnova_corpus = True if args.shopnova_corpus or path_looks_shopnova else True

    try:
        result = run_eligibility_batch(
            tickets_path=args.tickets,
            metadata_inspection_permitted=args.metadata_inspection_permitted,
            dual_review_capacity=args.dual_review_capacity,
            shopnova_corpus=shopnova_corpus,
            floor=args.floor,
        )
    except EligibilityBatchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tickets_path": str(args.tickets),
        "shopnova_corpus": shopnova_corpus,
        "synthetic_corpus": args.synthetic_corpus,
        "path_looks_like_shopnova": path_looks_shopnova,
        "metadata_inspection_permitted": args.metadata_inspection_permitted,
        "dual_review_capacity": args.dual_review_capacity,
        "floor": args.floor,
        "commit_sha": _git_commit_sha(),
        "working_tree_dirty": _working_tree_dirty(),
        "dataset_sha256": _sha256_file(args.tickets),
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
                "shopnova_corpus": shopnova_corpus,
                "out": str(args.out),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
