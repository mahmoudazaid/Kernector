#!/usr/bin/env python3
"""Score standalone Graphify retrieval against independently reviewed files.

Labels come from source review of ShopNova/ERPNext files that implement or
register the ticketed surface. Graphify predictions are not used as labels.
Scores are exploratory and not acceptance-grade.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
SPIKE = SCRIPTS.parent
DEFAULT_LABELS = (
    SPIKE / "deliverables" / "733" / "rca" / "graphify" / "graphify_standalone_after_score.json"
)


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _prf(tp: int, fp: int, fn: int) -> dict[str, float | None]:
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    if precision is None or recall is None or precision + recall == 0:
        f1 = None if precision is None or recall is None else 0.0
    else:
        f1 = 2 * precision * recall / (precision + recall)
    return {
        "precision": None if precision is None else round(precision, 4),
        "recall": None if recall is None else round(recall, 4),
        "f1": None if f1 is None else round(f1, 4),
    }


def score_probe(probe: dict[str, Any], labels: dict[str, Any]) -> dict[str, Any]:
    """Compare retrieved unique files with reviewed expected files.

    Args:
        probe (dict[str, Any]): Graphify standalone probe artifact.
        labels (dict[str, Any]): Prior score file that holds expected files only.

    Returns:
        dict[str, Any]: Exploratory retrieval metrics and per-case comparison.
    """
    label_by_id = {case["case_id"]: case for case in labels.get("cases") or []}
    cases: list[dict[str, Any]] = []
    tp = fp = fn = 0
    hooks_expected = 0
    hooks_retrieved = 0
    applicable = 0
    na = 0
    hit_counts: list[int] = []
    elapsed: list[float] = []
    for case in probe.get("cases") or []:
        case_id = str(case.get("case_id"))
        label = label_by_id.get(case_id) or {}
        expected = label.get("expected_files")
        retrieved = [str(item) for item in (case.get("unique_source_files") or [])]
        record: dict[str, Any] = {
            "case_id": case_id,
            "hit_count": case.get("hit_count"),
            "hooks_retrieved": bool(case.get("hooks_retrieved")),
            "shopnova_hooks_retrieved": any(
                item.endswith("shopnova/hooks.py") or item == "shopnova/hooks.py"
                for item in retrieved
            ),
        }
        if case.get("hit_count") is not None:
            hit_counts.append(int(case["hit_count"]))
        if case.get("elapsed_ms") is not None:
            elapsed.append(float(case["elapsed_ms"]))
        if not expected:
            record.update({"status": "NOT_APPLICABLE", "expected_files": None})
            na += 1
            cases.append(record)
            continue
        applicable += 1
        expected_set = set(expected)
        retrieved_set = set(retrieved)
        hits = sorted(expected_set & retrieved_set)
        missing = sorted(expected_set - retrieved_set)
        irrelevant = sorted(retrieved_set - expected_set)
        tp += len(hits)
        fn += len(missing)
        fp += len(irrelevant)
        if "shopnova/hooks.py" in expected_set:
            hooks_expected += 1
            if record["shopnova_hooks_retrieved"]:
                hooks_retrieved += 1
        record.update(
            {
                "status": "APPLICABLE",
                "expected_files": expected,
                "retrieved_expected_hits": hits,
                "missing_from_retrieval": missing,
                "irrelevant_retrieved_file_count": len(irrelevant),
                "unique_retrieved_file_count": len(retrieved_set),
            }
        )
        cases.append(record)
    metrics = _prf(tp, fp, fn)
    return {
        "acceptance_grade": False,
        "dual_reviewed": False,
        "label_source": labels.get("label_source"),
        "applicable_cases": applicable,
        "not_applicable_cases": na,
        "case_count": len(cases),
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "retrieval_precision": metrics["precision"],
        "retrieval_recall": metrics["recall"],
        "retrieval_f1": metrics["f1"],
        "hooks_expected_cases": hooks_expected,
        "hooks_retrieved_cases": hooks_retrieved,
        "mean_hit_count": round(sum(hit_counts) / len(hit_counts), 3) if hit_counts else None,
        "mean_elapsed_ms": round(sum(elapsed) / len(elapsed), 1) if elapsed else None,
        "cases": cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Score Graphify standalone probe")
    parser.add_argument("--probe", required=True)
    parser.add_argument("--labels", default=str(DEFAULT_LABELS))
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--file-field",
        default="unique_source_files",
        help="Probe field holding retrieved files: unique_source_files or selected_source_files",
    )
    args = parser.parse_args()
    probe = _read(Path(args.probe))
    if args.file_field != "unique_source_files":
        rewritten = []
        for case in probe.get("cases") or []:
            item = dict(case)
            item["unique_source_files"] = list(case.get(args.file_field) or [])
            rewritten.append(item)
        probe = {**probe, "cases": rewritten, "scored_file_field": args.file_field}
    payload = score_probe(probe, _read(Path(args.labels)))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "output": str(out),
                "retrieval_precision": payload["retrieval_precision"],
                "retrieval_recall": payload["retrieval_recall"],
                "hooks_retrieved_cases": payload["hooks_retrieved_cases"],
                "mean_hit_count": payload["mean_hit_count"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
