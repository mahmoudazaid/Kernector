#!/usr/bin/env python3
"""Read-only ShopNova candidate inventory for #734 feasibility.

Does not invent eligibility. Prints type/status distributions and fields present
so reviewers can apply the PROTOCOL eligibility rubric.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATASET = ROOT / "datasets" / "shopnova" / "v1"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
        help="Path to shopnova v1 dataset directory",
    )
    args = parser.parse_args()
    corpus_path = args.dataset / "corpus.json"
    meta_path = args.dataset / "dataset_meta.json"
    corpus = json.loads(corpus_path.read_text())
    sha = hashlib.sha256(corpus_path.read_bytes()).hexdigest()
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}

    types: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    field_presence: Counter[str] = Counter()
    interest_fields = (
        "source_id",
        "source_type",
        "title",
        "description",
        "content",
        "status",
        "epic_name",
        "components",
        "labels",
        "relationships",
        "test_plans",
        "test_type",
        "manual_test_steps",
        "acceptance_criteria_checklist",
        "assignee",
        "reporter",
        "created_at",
        "updated_at",
        "resolved_at",
        "severity",
        "story_points",
        "attachments",
        "sprints",
    )

    with_description = 0
    with_relationships = 0
    with_test_signal = 0
    for item in corpus:
        if not isinstance(item, dict):
            continue
        types[str(item.get("source_type") or "unknown")] += 1
        statuses[str(item.get("status") or "unknown")] += 1
        for field in interest_fields:
            value = item.get(field)
            if value not in (None, "", [], {}):
                field_presence[field] += 1
        if item.get("description") or item.get("content"):
            with_description += 1
        if item.get("relationships"):
            with_relationships += 1
        if (
            item.get("test_plans")
            or item.get("test_type")
            or item.get("manual_test_steps")
            or item.get("source_type") == "test"
        ):
            with_test_signal += 1

    report = {
        "dataset": str(args.dataset),
        "ticket_count": len(corpus),
        "corpus_sha256": sha,
        "integrity_status": meta.get("integrity_status"),
        "by_source_type": dict(types.most_common()),
        "by_status": dict(statuses.most_common()),
        "field_presence_counts": dict(field_presence.most_common()),
        "heuristic_coverage": {
            "with_description_or_content": with_description,
            "with_relationships": with_relationships,
            "with_test_signal": with_test_signal,
        },
        "note": (
            "Eligibility for core cases requires human rubric application; "
            "this script only inventories raw field coverage. Heuristic counts "
            "are not ground-truth case yields."
        ),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
