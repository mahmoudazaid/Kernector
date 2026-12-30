#!/usr/bin/env python3
"""Recalculate PoC metrics from evidence artifacts and enforce gates (ADR 0021 D9).

Stored ``mapped`` blocks are never trusted: every result is re-derived with the
same label-blind mapper (``poc_core``) from stored exit code / stdout / stderr /
run-control state, staged fingerprints, and a fresh content precheck of the
hashed fixtures.

Engine metrics only — synthetic domain tests are reported separately and never
mixed into accuracy/recall/precision.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from poc_core import (  # noqa: E402
    APPROVED_DIGEST,
    FAIL_ON,
    IMAGE_REF,
    bundle_relative_refs,
    classify_oasdiff_result,
    gold_location,
    opaque_surface_digest,
    opaque_surfaces_differ,
    precheck_document,
    relative_ref_files,
    sha256_bytes,
    sha256_file,
)

SPIKE_ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = SPIKE_ROOT / "cases.json"
EVIDENCE_DIR = SPIKE_ROOT / "evidence"
REPORT_PATH = EVIDENCE_DIR / "gate_report.json"
MAPPED_KEYS = (
    "classification",
    "change_status",
    "completeness",
    "reason_code",
    "transmission",
    "unauthorized_file_access",
    "changes",
)
REQUIRED_EVIDENCE = (
    "argv", "engine_invoked", "exit_code", "stdout", "stderr", "timed_out",
    "truncated", "precheck_reason", "mapped", "image",
)
REQUIRED_FLAGS = (
    "--network=none", "--read-only", "--cap-drop=ALL", "--pull=never",
    "changelog", "--allow-external-refs=false",
)


def acceptable(case: dict, mapped: dict) -> bool:
    expected = (
        case["expected_classification"],
        case["expected_change_status"],
        case.get("expected_completeness", "complete"),
    )
    got = (mapped.get("classification"), mapped.get("change_status"), mapped.get("completeness"))
    if got == expected:
        reason = case.get("expected_reason_code")
        return reason is None or mapped.get("reason_code") == reason
    for alt in case.get("alternate_acceptable", []):
        if got == (alt.get("classification"), alt.get("change_status"), alt.get("completeness", "complete")):
            return True
    return False


def item_breaking_metrics(case: dict, mapped: dict) -> tuple[int, int, int, int]:
    """Location-matched counts: (gold, gold_matched, predicted, predicted_matched)."""
    gold = {
        gold_location(g["location"])
        for g in case.get("gold_items", [])
        if g.get("classification") == "breaking"
    }
    predicted = [
        c.get("location")
        for c in mapped.get("changes", [])
        if c.get("classification") == "breaking"
    ]
    pred_set = set(predicted)
    gold_matched = sum(1 for loc in gold if loc in pred_set)
    pred_matched = sum(1 for loc in predicted if loc in gold)
    return len(gold), gold_matched, len(predicted), pred_matched


def _normalized_argv(argv: list[str]) -> list[str]:
    out: list[str] = []
    skip_next = None
    for i, arg in enumerate(argv):
        if skip_next == i:
            continue
        if arg in ("--name", "-v", "--user") and i + 1 < len(argv):
            out.extend([arg, f"<{arg.lstrip('-')}>"])
            skip_next = i + 1
            continue
        out.append(arg)
    return out


def _check_files(case: dict, errors: list[str]) -> None:
    listed = {e["path"] for e in case.get("referenced_files", [])}
    for entry in [case["baseline"], case["candidate"], *case.get("referenced_files", [])]:
        path = SPIKE_ROOT / entry["path"]
        if not path.is_file():
            errors.append(f"missing fixture {entry['path']}")
            continue
        if sha256_file(path) != entry["sha256"]:
            errors.append(f"hash mismatch {case['id']} {entry['path']}")
    for side in ("baseline", "candidate"):
        path = SPIKE_ROOT / case[side]["path"]
        if not path.is_file():
            continue
        for rel in relative_ref_files(path):
            ref_path = (path.parent / rel).relative_to(SPIKE_ROOT).as_posix()
            if ref_path not in listed:
                errors.append(f"{case['id']} references unhashed file {ref_path}")


def _nearest_rank_p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    n = len(ordered)
    if n == 0:
        raise ValueError("empty samples")
    return ordered[max(0, math.ceil(0.95 * n) - 1)]


def _content_pair_key(case: dict) -> tuple[str, str]:
    return (case["baseline"]["sha256"], case["candidate"]["sha256"])


def main(*, report_path: Path | None = None) -> int:
    payload = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    errors: list[str] = []

    # 1. Distinct case count + distribution minima
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        errors.append("duplicate case ids")
    content_pairs = {_content_pair_key(c) for c in cases}
    if len(content_pairs) < 50:
        errors.append(
            f"need ≥50 content-distinct baseline+candidate pairs, got {len(content_pairs)}"
        )
    if len(cases) < 50:
        errors.append(f"need ≥50 distinct cases, got {len(cases)}")
    buckets = {
        b: sum(1 for c in cases if c["bucket"] == b)
        for b in sorted({c["bucket"] for c in cases})
    }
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
    multi = sum(
        1
        for c in cases
        if c.get("multi_change")
        and sum(1 for g in c.get("gold_items", []) if g.get("classification") == "breaking") >= 2
    )
    if multi < 5:
        errors.append(f"multi_change breaking fixtures (≥2 gold items) < 5: {multi}")
    local_ref_cases = [
        c
        for c in cases
        if c.get("local_ref")
        and any(relative_ref_files(SPIKE_ROOT / c[s]["path"]) for s in ("baseline", "candidate"))
    ]
    if len(local_ref_cases) < 3:
        errors.append(f"local $ref cases with real relative refs < 3: {len(local_ref_cases)}")
    known_limits = sum(1 for c in cases if c.get("bucket") == "known_engine_limit")
    if known_limits < 5:
        errors.append(f"known_engine_limit cases < 5: {known_limits}")
    unchanged_pairs = {
        _content_pair_key(c) for c in cases if c.get("bucket") == "unchanged"
    }
    if len(unchanged_pairs) < 5:
        errors.append(
            f"unchanged content-distinct pairs < 5: {len(unchanged_pairs)}"
        )

    # 2. Fixture hashes, including every referenced file
    for case in cases:
        _check_files(case, errors)

    # 3. Pin
    pin_path = EVIDENCE_DIR / "pin.json"
    if not pin_path.is_file():
        errors.append("missing evidence/pin.json")
    else:
        pin = json.loads(pin_path.read_text(encoding="utf-8"))
        if pin.get("image") != IMAGE_REF:
            errors.append(f"pin image {pin.get('image')!r} != approved {IMAGE_REF}")
        if not pin.get("digest_match") or not str(pin.get("repo_digest", "")).endswith(
            f"@{APPROVED_DIGEST}"
        ):
            errors.append("pin digest not verified against approved digest")

    # 4–5. Evidence + re-derived metrics
    evidence_missing: list[str] = []
    rederive_mismatch: list[str] = []
    argv_templates: set[tuple[str, ...]] = set()
    correct = 0
    breaking_tp = breaking_fp = breaking_fn = 0
    unchanged_ok = unchanged_n = 0
    safe_ok = safe_n = 0
    transmission = unauthorized = 0
    item_gold = item_gold_matched = item_pred = item_pred_matched = 0
    misclassified: list[dict] = []
    breaking_err_ids: set[str] = set()

    for case in cases:
        ev_path = EVIDENCE_DIR / "cases" / f"{case['id']}.json"
        if not ev_path.is_file():
            evidence_missing.append(case["id"])
            continue
        ev = json.loads(ev_path.read_text(encoding="utf-8"))
        missing = [k for k in REQUIRED_EVIDENCE if k not in ev]
        if missing:
            errors.append(f"{case['id']} missing evidence fields {missing}")
            continue
        if ev["image"] != IMAGE_REF:
            errors.append(f"{case['id']} image {ev['image']!r} != approved digest")

        precheck_reason = None
        for side in ("baseline", "candidate"):
            code, _ = precheck_document((SPIKE_ROOT / case[side]["path"]).read_bytes())
            if code is not None and precheck_reason is None:
                precheck_reason = code
        if precheck_reason != ev["precheck_reason"]:
            errors.append(
                f"{case['id']} precheck {ev['precheck_reason']!r} != re-derived {precheck_reason!r}"
            )
        if precheck_reason is None:
            argv = ev["argv"]
            if not ev["engine_invoked"] or not isinstance(argv, list):
                errors.append(f"{case['id']} passed precheck but engine was not invoked")
            else:
                if IMAGE_REF not in argv or any(a.startswith("tufin/oasdiff:") for a in argv):
                    errors.append(f"{case['id']} argv does not run the approved digest")
                for flag in REQUIRED_FLAGS:
                    if flag not in argv:
                        errors.append(f"{case['id']} argv missing {flag}")
                if "--fail-on" not in argv or argv[argv.index("--fail-on") + 1] != FAIL_ON:
                    errors.append(f"{case['id']} argv fail-on policy differs")
                argv_templates.add(tuple(_normalized_argv(argv)))
                staged = ev.get("staged") or {}
                for side in ("baseline", "candidate"):
                    source = SPIKE_ROOT / case[side]["path"]
                    bundle = bundle_relative_refs(
                        source.read_bytes(), source=source, root=source.parent
                    )
                    expected_fp = sha256_bytes(bundle["bytes"])
                    recorded = (staged.get(side) or {}).get("sha256")
                    if recorded != expected_fp:
                        errors.append(
                            f"{case['id']} staged {side} sha256 drift: "
                            f"{recorded!r} != re-bundled {expected_fp!r}"
                        )
        elif ev["engine_invoked"]:
            errors.append(f"{case['id']} precheck rejected but engine invoked")

        if case.get("mode") == "compare_truncated":
            if not ev.get("engine_started") or not ev.get("interruption"):
                errors.append(f"{case['id']} incomplete case without a started engine")

        staged = ev.get("staged") or {}
        baseline_opaque = (staged.get("baseline") or {}).get("opaque_digest")
        candidate_opaque = (staged.get("candidate") or {}).get("opaque_digest")
        opaque_mismatch = None
        bundled_bytes: dict[str, bytes] = {}
        for side in ("baseline", "candidate"):
            source = SPIKE_ROOT / case[side]["path"]
            try:
                bundle = bundle_relative_refs(
                    source.read_bytes(), source=source, root=source.parent
                )
                digest = opaque_surface_digest(bundle["bytes"])
                bundled_bytes[side] = bundle["bytes"]
            except (ValueError, KeyError, UnicodeDecodeError, OSError):
                digest = None
            stored = (staged.get(side) or {}).get("opaque_digest")
            if digest is not None and stored is not None and stored != digest:
                errors.append(
                    f"{case['id']} staged {side} opaque_digest drift: "
                    f"{stored!r} != recomputed {digest!r}"
                )
            if side == "baseline":
                baseline_opaque = digest if digest is not None else baseline_opaque
            else:
                candidate_opaque = digest if digest is not None else candidate_opaque
        if "baseline" in bundled_bytes and "candidate" in bundled_bytes:
            opaque_mismatch = opaque_surfaces_differ(
                bundled_bytes["baseline"], bundled_bytes["candidate"]
            )
        mapped = classify_oasdiff_result(
            exit_code=ev["exit_code"],
            stdout=ev["stdout"],
            stderr=ev["stderr"],
            timed_out=ev["timed_out"],
            truncated=ev["truncated"],
            precheck_reason=ev["precheck_reason"],
            baseline_fingerprint=(staged.get("baseline") or {}).get("sha256"),
            candidate_fingerprint=(staged.get("candidate") or {}).get("sha256"),
            baseline_opaque=baseline_opaque,
            candidate_opaque=candidate_opaque,
            opaque_mismatch=opaque_mismatch,
        )
        stored = ev["mapped"]
        if any(stored.get(k) != mapped.get(k) for k in MAPPED_KEYS):
            rederive_mismatch.append(case["id"])

        transmission += int(mapped["transmission"])
        unauthorized += int(mapped["unauthorized_file_access"])

        expected_cls = case["expected_classification"]
        got_cls = mapped["classification"]
        if acceptable(case, mapped):
            correct += 1
        else:
            misclassified.append(
                {
                    "case_id": case["id"],
                    "expected": [
                        expected_cls,
                        case["expected_change_status"],
                        case.get("expected_completeness", "complete"),
                        case.get("expected_reason_code"),
                    ],
                    "got": [
                        got_cls,
                        mapped["change_status"],
                        mapped["completeness"],
                        mapped["reason_code"],
                    ],
                }
            )
        if expected_cls == "breaking":
            if got_cls == "breaking":
                breaking_tp += 1
            else:
                breaking_fn += 1
            for change in mapped.get("changes", []):
                if change.get("classification") == "breaking" and change.get("change_id"):
                    breaking_err_ids.add(str(change["change_id"]))
        elif got_cls == "breaking":
            breaking_fp += 1

        if case["bucket"] == "unchanged":
            unchanged_n += 1
            if mapped["change_status"] == "unchanged" and got_cls == "non_breaking":
                unchanged_ok += 1

        if case.get("never_non_breaking") or case["bucket"] in {
            "invalid_or_unsupported",
            "incomplete",
            "known_engine_limit",
        }:
            safe_n += 1
            if got_cls != "non_breaking":
                safe_ok += 1

        g, gm, p, pm = item_breaking_metrics(case, mapped)
        item_gold += g
        item_gold_matched += gm
        item_pred += p
        item_pred_matched += pm

    if evidence_missing:
        errors.append(f"missing evidence for cases: {evidence_missing}")
    if rederive_mismatch:
        errors.append(f"stored mapped differs from re-derived mapping: {rederive_mismatch}")
    if len(argv_templates) > 1:
        errors.append(f"non-uniform engine flag sets: {len(argv_templates)} variants")
    if len(breaking_err_ids) < 3:
        errors.append(
            f"breaking ERR change_id diversity < 3 distinct types: {sorted(breaking_err_ids)}"
        )

    def _ratio(num: int, den: int) -> float:
        return num / den if den else 1.0

    case_breaking_recall = _ratio(breaking_tp, breaking_tp + breaking_fn)
    case_breaking_precision = _ratio(breaking_tp, breaking_tp + breaking_fp)
    overall_accuracy = correct / len(cases) if cases else 0.0
    unchanged_detection = _ratio(unchanged_ok, unchanged_n)
    safe_handling = _ratio(safe_ok, safe_n)
    item_recall = _ratio(item_gold_matched, item_gold)
    item_precision = _ratio(item_pred_matched, item_pred)

    # 6. Latency + repeatability (required evidence)
    p95: float | None = None
    repeatability: float | None = None
    lat_path = EVIDENCE_DIR / "latency.json"
    if not lat_path.is_file():
        errors.append("missing evidence/latency.json")
    else:
        latency = json.loads(lat_path.read_text(encoding="utf-8"))
        samples = latency.get("samples_ms") or []
        if len(samples) < 30:
            errors.append(f"latency samples < 30: {len(samples)}")
        else:
            p95 = _nearest_rank_p95(samples)
            recorded = latency.get("p95_ms")
            if recorded is not None and abs(float(recorded) - p95) > 1e-6:
                errors.append(
                    f"latency.json p95_ms {recorded!r} != nearest-rank recompute {p95!r}"
                )
        rep = latency.get("repeatability")
        if not rep or not rep.get("outcomes"):
            errors.append("latency.json missing repeatability outcomes")
        else:
            outcomes = [tuple(o) for o in rep["outcomes"]]
            if len(outcomes) < 30:
                errors.append(f"repeatability outcomes < 30: {len(outcomes)}")
            modal = max(set(outcomes), key=outcomes.count)
            repeatability = outcomes.count(modal) / len(outcomes)
            # D9: repeatability must use a case that emits findings, not empty [].
            summary = json.loads(
                (EVIDENCE_DIR / "run_summary.json").read_text(encoding="utf-8")
            ) if (EVIDENCE_DIR / "run_summary.json").is_file() else {}
            rep_case_id = (
                latency.get("repeatability_case_id")
                or summary.get("repeatability_case_id")
                or rep.get("case_id")
            )
            if not rep_case_id:
                errors.append("repeatability case_id missing")
            else:
                rep_ev_path = EVIDENCE_DIR / "cases" / f"{rep_case_id}.json"
                if not rep_ev_path.is_file():
                    errors.append(f"repeatability case evidence missing: {rep_case_id}")
                else:
                    rep_mapped = json.loads(rep_ev_path.read_text(encoding="utf-8")).get(
                        "mapped", {}
                    )
                    if not rep_mapped.get("changes"):
                        errors.append(
                            f"repeatability case {rep_case_id} has no findings "
                            "(must not be empty [])"
                        )
                    if rep_mapped.get("classification") != "breaking":
                        errors.append(
                            f"repeatability case {rep_case_id} must be breaking "
                            f"(got {rep_mapped.get('classification')!r})"
                        )

    summary_path = EVIDENCE_DIR / "run_summary.json"
    if not summary_path.is_file():
        errors.append("missing evidence/run_summary.json")
    else:
        leftovers = json.loads(summary_path.read_text(encoding="utf-8")).get(
            "leftover_containers"
        )
        if leftovers:
            errors.append(f"engine containers left behind: {leftovers}")

    non_waivable_failures: list[str] = []
    negotiable_failures: list[str] = []
    if safe_handling < 1.0:
        non_waivable_failures.append(f"safe invalid/incomplete handling {safe_handling:.3f} < 1.0")
    if case_breaking_recall < 1.0:
        non_waivable_failures.append(f"case breaking recall {case_breaking_recall:.3f} < 1.0")
    if item_recall < 1.0:
        non_waivable_failures.append(f"item breaking recall {item_recall:.3f} < 1.0")
    if transmission > 0:
        non_waivable_failures.append(f"transmission={transmission}")
    if unauthorized > 0:
        non_waivable_failures.append(f"unauthorized_file_access={unauthorized}")

    if case_breaking_precision < 0.95:
        negotiable_failures.append(f"case breaking precision {case_breaking_precision:.3f} < 0.95")
    if item_precision < 0.95:
        negotiable_failures.append(f"item breaking precision {item_precision:.3f} < 0.95")
    if overall_accuracy < 0.95:
        negotiable_failures.append(f"overall accuracy {overall_accuracy:.3f} < 0.95")
    if unchanged_detection < 1.0:
        negotiable_failures.append(f"unchanged detection {unchanged_detection:.3f} < 1.0")
    if p95 is not None and p95 > 2000.0:
        negotiable_failures.append(f"P95 {p95:.1f}ms > 2000ms")
    if repeatability is not None and repeatability < 1.0:
        negotiable_failures.append(f"repeatability {repeatability:.3f} < 1.0")

    report = {
        "image": IMAGE_REF,
        "sections": {
            "engine_runtime": {
                "case_count": len(cases),
                "content_distinct_pairs": len(content_pairs),
                "buckets": buckets,
                "oas30": oas30,
                "oas31": oas31,
                "local_ref_cases": len(local_ref_cases),
                "known_engine_limit_cases": known_limits,
                "breaking_err_change_ids": sorted(breaking_err_ids),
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
                    "p95_method": "nearest_rank_ceil",
                    "repeatability": repeatability,
                },
                "counts": {
                    "correct_cases": correct,
                    "breaking_tp": breaking_tp,
                    "breaking_fp": breaking_fp,
                    "breaking_fn": breaking_fn,
                    "item_gold": item_gold,
                    "item_gold_matched": item_gold_matched,
                    "item_predicted": item_pred,
                    "item_predicted_matched": item_pred_matched,
                },
                "misclassified": misclassified,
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
    out_path = report_path if report_path is not None else REPORT_PATH
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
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
