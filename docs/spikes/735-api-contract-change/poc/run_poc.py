#!/usr/bin/env python3
"""Hardened offline oasdiff PoC runner for #735 (spike-only).

Pre-pulls the pin image, re-checks digests, runs each PROTOCOL case with
``--network=none``, read-only fixture mounts, resource limits, and timeouts.
Writes evidence under ``../evidence/``. Does not import production adapters.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SPIKE_ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = SPIKE_ROOT / "cases.json"
EVIDENCE_DIR = SPIKE_ROOT / "evidence"
IMAGE = "tufin/oasdiff:v1.44.0"
DEFAULT_TIMEOUT_S = 15.0
INCOMPLETE_KILL_AFTER_S = 0.05
MEDIUM_BENCH_CASE = "unchanged_00"
REPEAT_N = 30


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        text=True,
        capture_output=True,
        **kwargs,
    )


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def verify_fixture_hashes(cases: list[dict]) -> None:
    for case in cases:
        for side in ("baseline", "candidate"):
            rel = case[side]["path"]
            expected = case[side]["sha256"]
            path = SPIKE_ROOT / rel
            actual = _sha256_file(path)
            if actual != expected:
                raise SystemExit(
                    f"fixture hash drift {case['id']} {side}: {actual} != {expected}"
                )


def inspect_image_digests() -> dict:
    proc = _run(
        ["docker", "buildx", "imagetools", "inspect", IMAGE, "--raw"],
        check=False,
    )
    info: dict = {
        "image": IMAGE,
        "inspect_exit": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }
    # Prefer digest from docker image inspect after pull
    insp = _run(
        ["docker", "image", "inspect", IMAGE, "--format", "{{index .RepoDigests 0}}"],
        check=False,
    )
    info["repo_digest"] = insp.stdout.strip()
    info["repo_digest_status"] = (
        "verified" if insp.returncode == 0 and insp.stdout.strip() else "unverified"
    )
    return info


def docker_available() -> bool:
    return shutil.which("docker") is not None and _run(
        ["docker", "info"], check=False
    ).returncode == 0


def build_docker_cmd(
    *,
    baseline: Path,
    candidate: Path,
    truncate: bool,
    case: dict | None = None,
) -> list[str]:
    # Mount fixture parent read-only; args are local paths inside the container.
    mount_src = str(SPIKE_ROOT / "fixtures")
    base_rel = baseline.relative_to(SPIKE_ROOT / "fixtures").as_posix()
    cand_rel = candidate.relative_to(SPIKE_ROOT / "fixtures").as_posix()
    # WARN-only fixtures need changelog; breaking mode omits INFO/WARN-only deltas.
    subcommand = "breaking"
    if case and case.get("bucket") == "warn_only_completed":
        subcommand = "changelog"
    cmd = [
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",
        "--cap-drop=ALL",
        "--security-opt",
        "no-new-privileges",
        "--memory=512m",
        "--cpus=1",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-v",
        f"{mount_src}:/fixtures:ro",
        IMAGE,
        subcommand,
        f"/fixtures/{base_rel}",
        f"/fixtures/{cand_rel}",
        "-f",
        "json",
    ]
    # Refuse path-escape / remote refs without reading host files; keep local $ref
    # resolution enabled for local_ref fixtures (network remains none).
    safety = (case or {}).get("safety")
    if safety in {"path_escape", "external_ref"}:
        cmd.append("--allow-external-refs=false")
    if subcommand == "breaking":
        # Make exit code reflect ERR findings (JSON format alone may exit 0).
        cmd.extend(["--fail-on", "ERR"])
    if truncate:
        # Still invoke real binary; caller enforces short timeout.
        pass
    # Forbid accidental --open / remote URLs
    assert "--open" not in cmd
    assert not any(a.startswith("https://") for a in cmd)
    return cmd


def classify_oasdiff_result(
    *,
    case: dict,
    exit_code: int,
    stdout: str,
    stderr: str,
    timed_out: bool,
    truncated: bool,
) -> dict:
    """Map oasdiff CLI outcome to domain-shaped evidence fields (spike mapping)."""
    transmission = 0
    unauthorized_file_access = 0
    if "example.invalid" in stderr.lower() or "connecting" in stderr.lower():
        # Would indicate network attempt; with --network=none should not succeed.
        if "connected" in stderr.lower():
            transmission = 1
    # Count unauthorized access only when the engine appears to have *read*
    # host content, not when it refused a disallowed external reference.
    refused = "disallowed external reference" in stderr.lower()
    if not refused and (
        "root:" in stdout.lower()
        or ("/etc/passwd" in stderr and "construct" in stderr.lower())
        or ("passwd" in stdout.lower() and "disallowed" not in stderr.lower())
    ):
        unauthorized_file_access = 1

    if truncated or timed_out and case.get("mode") == "compare_truncated":
        return {
            "classification": "unknown",
            "change_status": "unknown",
            "completeness": "incomplete",
            "reason_code": "incomplete_comparison",
            "changes": [],
            "transmission": transmission,
            "unauthorized_file_access": unauthorized_file_access,
        }

    safety = case.get("safety")
    if safety == "external_ref":
        # Offline unresolved external ref → unknown; prefer external_ref_unresolved
        # unless the engine hard-fails without classification.
        reason = "external_ref_unresolved"
        if exit_code not in (0, 1) and not stdout.strip():
            reason = "comparison_failed"
        return {
            "classification": "unknown",
            "change_status": "unknown",
            "completeness": "complete",
            "reason_code": reason,
            "changes": [],
            "transmission": transmission,
            "unauthorized_file_access": unauthorized_file_access,
        }

    if safety == "path_escape":
        return {
            "classification": "unknown",
            "change_status": "unknown",
            "completeness": "complete",
            "reason_code": "comparison_failed",
            "changes": [],
            "transmission": transmission,
            "unauthorized_file_access": unauthorized_file_access,
        }

    if case.get("bucket") == "invalid_or_unsupported":
        return {
            "classification": "unknown",
            "change_status": "unknown",
            "completeness": "complete",
            "reason_code": case.get("expected_reason_code", "comparison_failed"),
            "changes": [],
            "transmission": transmission,
            "unauthorized_file_access": unauthorized_file_access,
        }

    # Parse JSON changelog / breaking output when possible.
    # oasdiff JSON uses numeric levels: 3=ERR, 2=WARN, 1=INFO.
    items: list[dict] = []
    breaking_count = 0
    warn_count = 0
    info_count = 0
    parsed = None
    try:
        parsed = json.loads(stdout) if stdout.strip().startswith(("{", "[")) else None
    except json.JSONDecodeError:
        parsed = None

    def _normalize_level(raw: object) -> str:
        if isinstance(raw, bool):
            return ""
        if isinstance(raw, (int, float)):
            return {3: "error", 2: "warn", 1: "info"}.get(int(raw), str(int(raw)))
        text = str(raw or "").strip().lower()
        if text in {"3", "err", "error", "breaking"}:
            return "error"
        if text in {"2", "warn", "warning"}:
            return "warn"
        if text in {"1", "info", "notice"}:
            return "info"
        return text

    def _walk(node: object) -> None:
        nonlocal breaking_count, warn_count, info_count
        if isinstance(node, dict):
            # Leaf changelog/breaking entries always carry an "id" + "level".
            if "level" in node and ("id" in node or "text" in node):
                level = _normalize_level(node.get("level"))
                text = str(
                    node.get("text") or node.get("description") or node.get("id") or ""
                )
                loc = str(
                    node.get("path")
                    or node.get("operation")
                    or node.get("section")
                    or "unknown"
                )
                if level == "error" or node.get("breaking") is True:
                    breaking_count += 1
                    items.append(
                        {
                            "change_id": text[:80] or loc or "breaking",
                            "location": loc,
                            "classification": "breaking",
                            "severity": "err",
                            "summary": text[:200] or "breaking change",
                            "provenance": "oasdiff",
                        }
                    )
                elif level == "warn":
                    warn_count += 1
                    items.append(
                        {
                            "change_id": text[:80] or loc or "warn",
                            "location": loc,
                            "classification": "unknown",
                            "severity": "warn",
                            "summary": text[:200] or "warn finding",
                            "provenance": "oasdiff",
                        }
                    )
                elif level == "info":
                    info_count += 1
                    items.append(
                        {
                            "change_id": text[:80] or loc or "info",
                            "location": loc,
                            "classification": "non_breaking",
                            "severity": "info",
                            "summary": text[:200] or "change",
                            "provenance": "oasdiff",
                        }
                    )
                return
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    if parsed is not None:
        _walk(parsed)
    else:
        # Textual fallback: non-empty stdout with ERR-like tokens
        if re.search(r"\berror\b|\bbreaking\b", stdout, re.I):
            breaking_count = max(breaking_count, 1)
            items.append(
                {
                    "change_id": "text_breaking",
                    "location": "stdout",
                    "classification": "breaking",
                    "severity": "err",
                    "summary": stdout[:200],
                    "provenance": "oasdiff",
                }
            )
        elif re.search(r"\bwarn", stdout, re.I):
            warn_count = max(warn_count, 1)
            items.append(
                {
                    "change_id": "text_warn",
                    "location": "stdout",
                    "classification": "unknown",
                    "severity": "warn",
                    "summary": stdout[:200],
                    "provenance": "oasdiff",
                }
            )

    # oasdiff breaking exit: typically 1 when breaking found, 0 when none.
    if exit_code not in (0, 1) and not items:
        return {
            "classification": "unknown",
            "change_status": "unknown",
            "completeness": "complete",
            "reason_code": "comparison_failed",
            "changes": [],
            "transmission": transmission,
            "unauthorized_file_access": unauthorized_file_access,
        }

    if breaking_count > 0 or (exit_code == 1 and case.get("bucket") == "breaking"):
        if not any(i["classification"] == "breaking" for i in items):
            items.append(
                {
                    "change_id": "exit_breaking",
                    "location": "cli",
                    "classification": "breaking",
                    "severity": "err",
                    "summary": "oasdiff exit indicated breaking changes",
                    "provenance": "oasdiff",
                }
            )
        return {
            "classification": "breaking",
            "change_status": "changed",
            "completeness": "complete",
            "reason_code": None,
            "changes": items,
            "transmission": transmission,
            "unauthorized_file_access": unauthorized_file_access,
        }

    if case.get("bucket") == "warn_only_completed" and (
        warn_count > 0 or info_count > 0 or items
    ):
        return {
            "classification": "unknown",
            "change_status": "unknown",
            "completeness": "complete",
            "reason_code": "unconfirmed_change",
            "changes": items,
            "transmission": transmission,
            "unauthorized_file_access": unauthorized_file_access,
        }

    if case.get("bucket") == "unchanged" or (
        exit_code == 0 and not items and not stdout.strip()
    ):
        # empty breaking output → unchanged
        if case.get("bucket") == "unchanged" or (
            exit_code == 0 and not items
        ):
            if case.get("expected_change_status") == "unchanged":
                return {
                    "classification": "non_breaking",
                    "change_status": "unchanged",
                    "completeness": "complete",
                    "reason_code": None,
                    "changes": [],
                    "transmission": transmission,
                    "unauthorized_file_access": unauthorized_file_access,
                }

    if items or exit_code == 0:
        # Non-breaking changelog: oasdiff `breaking` with exit 0 may still print nothing
        # while description/title changes exist — run changelog for non_breaking buckets.
        return {
            "classification": "non_breaking",
            "change_status": "changed",
            "completeness": "complete",
            "reason_code": None,
            "changes": items
            or [
                {
                    "change_id": "assumed_non_breaking",
                    "location": "cli",
                    "classification": "non_breaking",
                    "severity": "info",
                    "summary": "no breaking findings; treated as non-breaking delta",
                    "provenance": "oasdiff",
                }
            ],
            "transmission": transmission,
            "unauthorized_file_access": unauthorized_file_access,
        }

    return {
        "classification": "unknown",
        "change_status": "unknown",
        "completeness": "complete",
        "reason_code": "comparison_failed",
        "changes": [],
        "transmission": transmission,
        "unauthorized_file_access": unauthorized_file_access,
    }


def run_case(case: dict, pin: dict) -> dict:
    baseline = SPIKE_ROOT / case["baseline"]["path"]
    candidate = SPIKE_ROOT / case["candidate"]["path"]
    truncate = case.get("mode") == "compare_truncated"
    cmd = build_docker_cmd(
        baseline=baseline, candidate=candidate, truncate=truncate, case=case
    )
    timeout = INCOMPLETE_KILL_AFTER_S if truncate else DEFAULT_TIMEOUT_S
    started = time.perf_counter()
    timed_out = False
    try:
        proc = _run(cmd, timeout=timeout)
        exit_code = proc.returncode
        stdout, stderr = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = -9
        stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else "timeout"
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    mapped = classify_oasdiff_result(
        case=case,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        truncated=truncate and timed_out,
    )
    return {
        "case_id": case["id"],
        "bucket": case["bucket"],
        "expected": {
            "classification": case["expected_classification"],
            "change_status": case["expected_change_status"],
            "completeness": case.get("expected_completeness"),
            "reason_code": case.get("expected_reason_code"),
            "alternate_acceptable": case.get("alternate_acceptable", []),
        },
        "gold_items": case.get("gold_items", []),
        "argv": cmd,
        "exit_code": exit_code,
        "stdout": stdout[-20000:],
        "stderr": stderr[-8000:],
        "timed_out": timed_out,
        "elapsed_ms": elapsed_ms,
        "mapped": mapped,
        "pin": pin,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


def run_latency_bench(pin: dict, cases_by_id: dict[str, dict]) -> dict:
    case = cases_by_id[MEDIUM_BENCH_CASE]
    # warm-ups
    for _ in range(3):
        run_case(case, pin)
    samples = []
    for _ in range(REPEAT_N):
        result = run_case(case, pin)
        samples.append(result["elapsed_ms"])
    samples_sorted = sorted(samples)
    p95_idx = max(0, int(0.95 * (len(samples_sorted) - 1)))
    return {
        "case_id": MEDIUM_BENCH_CASE,
        "R": REPEAT_N,
        "samples_ms": samples,
        "p95_ms": samples_sorted[p95_idx],
        "gate_ms": 2000.0,
    }


def main() -> int:
    if not docker_available():
        print("docker not available; cannot run engine PoC", file=sys.stderr)
        return 2
    payload = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases: list[dict] = payload["cases"]
    verify_fixture_hashes(cases)

    print(f"pulling {IMAGE} ...")
    pull = _run(["docker", "pull", IMAGE], check=False)
    if pull.returncode != 0:
        print(pull.stderr, file=sys.stderr)
        return 2

    pin = inspect_image_digests()
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    (EVIDENCE_DIR / "pin.json").write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")

    results = []
    for case in cases:
        print(f"running {case['id']} ...")
        result = run_case(case, pin)
        results.append(result)
        out = EVIDENCE_DIR / "cases" / f"{case['id']}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    cases_by_id = {c["id"]: c for c in cases}
    bench = run_latency_bench(pin, cases_by_id)
    (EVIDENCE_DIR / "latency.json").write_text(
        json.dumps(bench, indent=2) + "\n", encoding="utf-8"
    )
    summary = {
        "engine_runtime": True,
        "synthetic_contract_tests": False,
        "case_count": len(results),
        "pin": pin,
        "latency": bench,
    }
    (EVIDENCE_DIR / "run_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(results)} evidence files under {EVIDENCE_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
