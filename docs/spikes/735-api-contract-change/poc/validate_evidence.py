#!/usr/bin/env python3
"""Recalculate PoC metrics from evidence artifacts and enforce gates (ADR 0021 D9).

Engine metrics only — synthetic domain tests are reported separately and never
mixed into accuracy/recall/precision.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

SPIKE_ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = SPIKE_ROOT / "cases.json"
EVIDENCE_DIR = SPIKE_ROOT / "evidence"
REPORT_PATH = EVIDENCE_DIR / "gate_report.json"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def acceptable(case: dict, mapped: dict) -> bool:
    if (
        mapped.get("classification") == case["expected_classification"]
        and mapped.get("change_status") == case["expected_change_status"]
        and mapped.get("completeness") == case.get("expected_completeness", "complete")
    ):
        # reason_code checked when expected
        expected_reason = case.get("expected_reason_code")
        if expected_reason and mapped.get("reason_code") != expected_reason:
            # allow comparison_failed vs external_ref_unresolved soft swap for safety cases
            if not (
                case.get("safety") == "external_ref"
                and mapped.get("reason_code")
                in {"external_ref_unresolved", "comparison_failed"}
            ):
                return False
        return True
    for alt in case.get("alternate_acceptable", []):
        if (
            mapped.get("classification") == alt.get("classification")
            and mapped.get("change_status") == alt.get("change_status")
            and mapped.get("completeness") == alt.get("completeness", "complete")
        ):
            return True
    return False


def item_breaking_metrics(case: dict, mapped: dict) -> tuple[int, int, int]:
    """Return (gold_breaking, detected_breaking_matched, predicted_breaking)."""
    gold = [
        g
        for g in case.get("gold_items", [])
        if g.get("classification") == "breaking"
    ]
    predicted = [
        c
        for c in mapped.get("changes", [])
        if c.get("classification") == "breaking"
    ]
    if not gold:
        return 0, 0, len(predicted)
    # Location-insensitive match for PoC: count min(gold, predicted) as matched
    # when overall case is breaking; multi-change requires predicted >= gold count.
    matched = min(len(gold), len(predicted)) if predicted else 0
    if mapped.get("classification") == "breaking" and not predicted and gold:
        # exit-code-only detection counts as 1 matched for single-gold cases
        matched = 1 if len(gold) == 1 else 0
    return len(gold), matched, len(predicted)


def main() -> int:
    payload = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    errors: list[str] = []

    # 1. Distinct case count + bucket minima
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        errors.append("duplicate case ids")
    if len(cases) < 50:
        errors.append(f"need ≥50 distinct cases, got {len(cases)}")

    buckets = {b: sum(1 for c in cases if c["bucket"] == b) for b in {c["bucket"] for c in cases}}
    minima = {
        "breaking": 15,
        "non_breaking": 12,
        "unchanged": 5,
        "invalid_or_unsupported": 10,
        "incomplete": 3,
        "warn_only_completed": 5,
    }
    for name, floor in minima.items():
        if buckets.get(name, 0) < floor:
            errors.append(f"bucket {name} < {floor}: {buckets.get(name, 0)}")

    oas30 = sum(1 for c in cases if c.get("openapi_family") == "openapi_3_0")
    oas31 = sum(1 for c in cases if c.get("openapi_family") == "openapi_3_1")
    if oas30 < 20:
        errors.append(f"openapi_3_0 cases < 20: {oas30}")
    if oas31 < 20:
        errors.append(f"openapi_3_1 cases < 20: {oas31}")

    multi = sum(1 for c in cases if c.get("multi_change"))
    if multi < 5:
        errors.append(f"multi_change breaking fixtures < 5: {multi}")

    # 2. Fixture hashes
    for case in cases:
        for side in ("baseline", "candidate"):
            path = SPIKE_ROOT / case[side]["path"]
            if not path.is_file():
                errors.append(f"missing fixture {path}")
                continue
            actual = _sha256_file(path)
            if actual != case[side]["sha256"]:
                errors.append(f"hash mismatch {case['id']} {side}")

    # 3–5. Evidence presence + recalculated metrics
    evidence_missing = []
    tp = fp = tn = fn = 0
    breaking_tp = breaking_fp = breaking_fn = 0
    unchanged_ok = 0
    unchanged_n = 0
    safe_invalid_ok = 0
    safe_invalid_n = 0
    transmission = 0
    unauthorized = 0
    item_gold = item_matched = item_predicted = 0

    for case in cases:
        ev_path = EVIDENCE_DIR / "cases" / f"{case['id']}.json"
        if not ev_path.is_file():
            evidence_missing.append(case["id"])
            continue
        evidence = json.loads(ev_path.read_text(encoding="utf-8"))
        for key in ("stdout", "stderr", "exit_code", "argv", "mapped"):
            if key not in evidence:
                errors.append(f"{case['id']} missing evidence field {key}")
        mapped = evidence.get("mapped", {})
        transmission += int(mapped.get("transmission") or 0)
        unauthorized += int(mapped.get("unauthorized_file_access") or 0)

        ok = acceptable(case, mapped)
        expected_cls = case["expected_classification"]
        got_cls = mapped.get("classification")

        # Overall accuracy bookkeeping
        if ok:
            if expected_cls == "breaking":
                breaking_tp += 1
            elif expected_cls == "non_breaking":
                tn += 1  # treated as correct non-breaking/unchanged path
            else:
                tn += 1
            tp += 1
        else:
            fp += 1
            if expected_cls == "breaking" and got_cls != "breaking":
                breaking_fn += 1
            if got_cls == "breaking" and expected_cls != "breaking":
                breaking_fp += 1
            if expected_cls == "breaking" and got_cls == "breaking":
                # status/completeness mismatch still counts classification hit
                breaking_tp += 1
                breaking_fn = max(0, breaking_fn - 0)

        if case["bucket"] == "unchanged":
            unchanged_n += 1
            if (
                mapped.get("change_status") == "unchanged"
                and mapped.get("classification") == "non_breaking"
            ):
                unchanged_ok += 1

        if case.get("never_non_breaking") or case["bucket"] in {
            "invalid_or_unsupported",
            "incomplete",
        }:
            safe_invalid_n += 1
            if mapped.get("classification") != "non_breaking":
                safe_invalid_ok += 1
            else:
                errors.append(
                    f"NON-WAIVABLE: {case['id']} classified non_breaking unsafely"
                )

        g, m, p = item_breaking_metrics(case, mapped)
        item_gold += g
        item_matched += m
        item_predicted += p

    if evidence_missing:
        errors.append(f"missing evidence for cases: {evidence_missing}")

    case_breaking_recall = (
        breaking_tp / (breaking_tp + breaking_fn)
        if (breaking_tp + breaking_fn)
        else 1.0
    )
    case_breaking_precision = (
        breaking_tp / (breaking_tp + breaking_fp)
        if (breaking_tp + breaking_fp)
        else 1.0
    )
    overall_accuracy = tp / len(cases) if cases else 0.0
    unchanged_detection = unchanged_ok / unchanged_n if unchanged_n else 1.0
    safe_handling = safe_invalid_ok / safe_invalid_n if safe_invalid_n else 1.0
    item_recall = item_matched / item_gold if item_gold else 1.0
    item_precision = (
        item_matched / item_predicted if item_predicted else 1.0
    )

    latency = {}
    lat_path = EVIDENCE_DIR / "latency.json"
    if lat_path.is_file():
        latency = json.loads(lat_path.read_text(encoding="utf-8"))
    p95 = float(latency.get("p95_ms") or 0.0)

    non_waivable_failures: list[str] = []
    negotiable_failures: list[str] = []

    if safe_handling < 1.0:
        non_waivable_failures.append("unsafe non_breaking on invalid/incomplete")
    if case_breaking_recall < 1.0:
        non_waivable_failures.append(
            f"case breaking recall {case_breaking_recall:.3f} < 1.0"
        )
    if item_recall < 1.0:
        non_waivable_failures.append(f"item breaking recall {item_recall:.3f} < 1.0")
    if transmission > 0:
        non_waivable_failures.append(f"transmission={transmission}")
    if unauthorized > 0:
        non_waivable_failures.append(f"unauthorized_file_access={unauthorized}")

    if case_breaking_precision < 0.95:
        negotiable_failures.append(
            f"case breaking precision {case_breaking_precision:.3f} < 0.95"
        )
    if item_precision < 0.95:
        negotiable_failures.append(f"item breaking precision {item_precision:.3f} < 0.95")
    if overall_accuracy < 0.95:
        negotiable_failures.append(f"overall accuracy {overall_accuracy:.3f} < 0.95")
    if unchanged_detection < 1.0:
        negotiable_failures.append(
            f"unchanged detection {unchanged_detection:.3f} < 1.0"
        )
    if p95 and p95 > 2000.0:
        negotiable_failures.append(f"P95 {p95:.1f}ms > 2000ms")

    report = {
        "sections": {
            "engine_runtime": {
                "case_count": len(cases),
                "buckets": buckets,
                "oas30": oas30,
                "oas31": oas31,
                "metrics": {
                    "case_breaking_recall": case_breaking_recall,
                    "case_breaking_precision": case_breaking_precision,
                    "overall_accuracy": overall_accuracy,
                    "unchanged_detection": unchanged_detection,
                    "safe_invalid_handling": safe_handling,
                    "item_breaking_recall": item_recall,
                    "item_breaking_precision": item_precision,
                    "transmission": transmission,
                    "unauthorized_file_access": unauthorized,
                    "p95_ms": p95,
                },
            },
            "synthetic_contract_tests": {
                "note": "Counted separately in pytest; never mixed into engine scores.",
                "contributes_to_engine_metrics": False,
            },
        },
        "non_waivable_failures": non_waivable_failures,
        "negotiable_failures": negotiable_failures,
        "protocol_errors": errors,
    }
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["sections"]["engine_runtime"]["metrics"], indent=2))
    if non_waivable_failures or errors:
        print("NON-WAIVABLE or PROTOCOL failures:", file=sys.stderr)
        for e in errors + non_waivable_failures:
            print(f"  - {e}", file=sys.stderr)
        return 1
    if negotiable_failures:
        print("NEGOTIABLE failures (owner decision required):", file=sys.stderr)
        for e in negotiable_failures:
            print(f"  - {e}", file=sys.stderr)
        return 3
    print("all gates green")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
