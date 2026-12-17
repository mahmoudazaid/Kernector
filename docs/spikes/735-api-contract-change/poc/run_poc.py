#!/usr/bin/env python3
"""Hardened offline oasdiff PoC runner for #735 (spike-only).

Pulls the approved image *by digest*, fails closed on digest drift, and runs
every case with one identical flag set (``changelog``, ``--fail-on ERR``,
``--allow-external-refs=false``, ``--network=none``, read-only mounts,
resource limits). Documents are prechecked and relative ``$ref`` files are
bundled before invocation. Mapping is label-blind (see ``poc_core``).
Writes evidence under ``../evidence/``. Does not import production adapters.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from poc_core import (  # noqa: E402
    APPROVED_DIGEST,
    FAIL_ON,
    IMAGE_REF,
    bundle_relative_refs,
    classify_oasdiff_result,
    opaque_surface_digest,
    opaque_surfaces_differ,
    precheck_document,
    sha256_bytes,
    sha256_file,
)

SPIKE_ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = SPIKE_ROOT / "cases.json"
EVIDENCE_DIR = SPIKE_ROOT / "evidence"
DEFAULT_TIMEOUT_S = 15.0
INTERRUPT_AFTER_S = 0.05
START_POLL_TIMEOUT_S = 15.0
MEDIUM_BENCH_CASE = "unchanged_00"
REPEATABILITY_CASE = "breaking_00"
REPEAT_N = 30
WARMUP_N = 3


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, check=False, **kwargs)


def case_files(case: dict) -> list[dict]:
    files = [case["baseline"], case["candidate"]]
    files.extend(case.get("referenced_files", []))
    return files


def verify_fixture_hashes(cases: list[dict]) -> None:
    for case in cases:
        for entry in case_files(case):
            actual = sha256_file(SPIKE_ROOT / entry["path"])
            if actual != entry["sha256"]:
                raise SystemExit(
                    f"fixture hash drift {case['id']} {entry['path']}: "
                    f"{actual} != {entry['sha256']}"
                )


def docker_available() -> bool:
    return shutil.which("docker") is not None and _run(["docker", "info"]).returncode == 0


def pull_and_verify_pin() -> dict:
    """Pull by digest and fail closed unless the local image matches it."""
    pull = _run(["docker", "pull", IMAGE_REF])
    if pull.returncode != 0:
        raise SystemExit(f"docker pull {IMAGE_REF} failed: {pull.stderr.strip()}")
    insp = _run(["docker", "image", "inspect", IMAGE_REF, "--format", "{{json .RepoDigests}}"])
    repo_digests = json.loads(insp.stdout) if insp.returncode == 0 and insp.stdout.strip() else []
    raw = _run(["docker", "buildx", "imagetools", "inspect", IMAGE_REF, "--raw"])
    raw_digest = (
        "sha256:" + sha256_bytes(raw.stdout.encode("utf-8")) if raw.returncode == 0 else None
    )
    matched = [d for d in repo_digests if d.endswith(f"@{APPROVED_DIGEST}")]
    pin = {
        "image": IMAGE_REF,
        "approved_digest": APPROVED_DIGEST,
        "repo_digests": repo_digests,
        "repo_digest": matched[0] if matched else None,
        "raw_index_sha256": raw_digest,
        "raw_index_matches": raw_digest == APPROVED_DIGEST if raw_digest else None,
        "digest_match": bool(matched) and raw_digest in (None, APPROVED_DIGEST),
    }
    if not pin["digest_match"]:
        raise SystemExit(f"digest drift: {json.dumps(pin)}")
    return pin


def build_docker_cmd(*, stage_dir: Path, name: str) -> list[str]:
    """Single flag set shared by every case; only name and mount source vary."""
    cmd = [
        "docker", "run",
        "--name", name,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "--cap-drop=ALL",
        "--security-opt", "no-new-privileges",
        "--memory=512m",
        "--cpus=1",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{stage_dir}:/fixtures:ro",
        IMAGE_REF,
        "changelog",
        "/fixtures/baseline.json",
        "/fixtures/candidate.json",
        "-f", "json",
        "--fail-on", FAIL_ON,
        "--allow-external-refs=false",
    ]
    assert "--open" not in cmd
    assert not any(a.startswith(("https://", "http://")) for a in cmd)
    return cmd


def _container_state(name: str) -> tuple[str, str]:
    proc = _run(["docker", "inspect", "-f", "{{.State.Status}}|{{.State.StartedAt}}", name])
    if proc.returncode != 0:
        return "", ""
    status, _, started_at = proc.stdout.strip().partition("|")
    return status, started_at


def _engine_started(started_at: str) -> bool:
    return bool(started_at) and not started_at.startswith("0001-")


def _execute(cmd: list[str], name: str, interrupt: bool) -> dict:
    """Run the engine; ``interrupt`` stops a started engine to force partial output."""
    run: dict = {
        "timed_out": False,
        "truncated": False,
        "engine_started": False,
        "interruption": None,
    }
    started = time.perf_counter()
    if not interrupt:
        try:
            proc = _run(cmd, timeout=DEFAULT_TIMEOUT_S)
            run.update(exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)
        except subprocess.TimeoutExpired as exc:
            _run(["docker", "kill", name])
            run.update(
                exit_code=None,
                stdout=exc.stdout if isinstance(exc.stdout, str) else "",
                stderr=exc.stderr if isinstance(exc.stderr, str) else "",
                timed_out=True,
            )
        run["elapsed_ms"] = (time.perf_counter() - started) * 1000.0
        run["engine_started"] = _engine_started(_container_state(name)[1])
        return run

    proc = subprocess.Popen(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    status, started_at = "", ""
    deadline = time.monotonic() + START_POLL_TIMEOUT_S
    while time.monotonic() < deadline:
        status, started_at = _container_state(name)
        if status in ("running", "exited", "dead") and _engine_started(started_at):
            break
        time.sleep(0.01)
    run["engine_started"] = _engine_started(started_at)
    if status == "running":
        time.sleep(INTERRUPT_AFTER_S)
        _run(["docker", "kill", name])
    stdout, stderr = proc.communicate(timeout=DEFAULT_TIMEOUT_S)
    run["elapsed_ms"] = (time.perf_counter() - started) * 1000.0
    exit_code = proc.returncode
    if exit_code is not None and exit_code >= 128:
        run["interruption"] = "container_killed_mid_run"
    else:
        # Engine finished before the stop landed: cut its real output in half.
        run["interruption"] = "real_output_truncated_after_completion"
        stdout = stdout[: len(stdout) // 2]
    run.update(exit_code=exit_code, stdout=stdout, stderr=stderr, truncated=True)
    return run


def _stage(case: dict, stage_dir: Path) -> dict:
    staged: dict = {}
    for side in ("baseline", "candidate"):
        source = SPIKE_ROOT / case[side]["path"]
        bundle = bundle_relative_refs(source.read_bytes(), source=source, root=source.parent)
        (stage_dir / f"{side}.json").write_bytes(bundle["bytes"])
        staged[side] = {
            "sha256": sha256_bytes(bundle["bytes"]),
            "opaque_digest": opaque_surface_digest(bundle["bytes"]),
            "bundled": bundle["bundled"],
            "referenced_files": bundle["referenced_files"],
            "unresolved_relative_refs": bundle["unresolved_relative_refs"],
        }
    return staged


def run_case(case: dict) -> dict:
    precheck: dict = {}
    precheck_reason = None
    failed_side = None
    for side in ("baseline", "candidate"):
        code, detail = precheck_document((SPIKE_ROOT / case[side]["path"]).read_bytes())
        precheck[side] = {"code": code, "detail": detail}
        if code is not None and precheck_reason is None:
            precheck_reason, failed_side = code, side

    record: dict = {
        "argv": None,
        "engine_invoked": False,
        "engine_started": False,
        "interruption": None,
        "staged": None,
        "exit_code": None,
        "stdout": "",
        "stderr": "",
        "timed_out": False,
        "truncated": False,
        "elapsed_ms": 0.0,
    }
    if precheck_reason is None:
        name = f"k735-{case['id'].replace('_', '-')}-{uuid.uuid4().hex[:8]}"
        stage_dir = Path(tempfile.mkdtemp(prefix="k735-"))
        try:
            stage_dir.chmod(0o755)
            record["staged"] = _stage(case, stage_dir)
            for side in ("baseline", "candidate"):
                (stage_dir / f"{side}.json").chmod(0o644)
            cmd = build_docker_cmd(stage_dir=stage_dir, name=name)
            record["argv"] = cmd
            record["engine_invoked"] = True
            # Run-control only: the harness interrupts the engine for these
            # cases; the mapper never sees the mode or any label.
            record.update(_execute(cmd, name, case.get("mode") == "compare_truncated"))
        finally:
            _run(["docker", "rm", "-f", name])
            shutil.rmtree(stage_dir, ignore_errors=True)

    staged = record.get("staged") or {}
    opaque_mismatch = None
    if precheck_reason is None:
        try:
            bundled = {}
            for side in ("baseline", "candidate"):
                source = SPIKE_ROOT / case[side]["path"]
                bundled[side] = bundle_relative_refs(
                    source.read_bytes(), source=source, root=source.parent
                )["bytes"]
            opaque_mismatch = opaque_surfaces_differ(
                bundled["baseline"], bundled["candidate"]
            )
        except (ValueError, KeyError, UnicodeDecodeError, OSError):
            opaque_mismatch = None
    mapped = classify_oasdiff_result(
        exit_code=record["exit_code"],
        stdout=record["stdout"],
        stderr=record["stderr"],
        timed_out=record["timed_out"],
        truncated=record["truncated"],
        precheck_reason=precheck_reason,
        baseline_fingerprint=(staged.get("baseline") or {}).get("sha256"),
        candidate_fingerprint=(staged.get("candidate") or {}).get("sha256"),
        baseline_opaque=(staged.get("baseline") or {}).get("opaque_digest"),
        candidate_opaque=(staged.get("candidate") or {}).get("opaque_digest"),
        opaque_mismatch=opaque_mismatch,
    )
    return {
        "case_id": case["id"],
        "bucket": case["bucket"],
        "precheck": precheck,
        "precheck_reason": precheck_reason,
        "failed_side": failed_side,
        **record,
        "mapped": mapped,
        "image": IMAGE_REF,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


def _nearest_rank_p95(samples: list[float]) -> float:
    """Nearest-rank P95: index ``ceil(0.95 * n) - 1`` on ascending samples."""
    ordered = sorted(samples)
    n = len(ordered)
    if n == 0:
        raise ValueError("empty samples")
    return ordered[max(0, math.ceil(0.95 * n) - 1)]


def run_latency_bench(case: dict) -> dict:
    for _ in range(WARMUP_N):
        run_case(case)
    samples: list[float] = []
    for _ in range(REPEAT_N):
        result = run_case(case)
        samples.append(result["elapsed_ms"])
    return {
        "case_id": case["id"],
        "R": REPEAT_N,
        "warmups": WARMUP_N,
        "samples_ms": samples,
        "p95_ms": _nearest_rank_p95(samples),
        "p95_method": "nearest_rank_ceil",
        "gate_ms": 2000.0,
    }


def run_repeatability(case: dict) -> dict:
    for _ in range(WARMUP_N):
        run_case(case)
    outcomes: list[tuple] = []
    for _ in range(REPEAT_N):
        result = run_case(case)
        m = result["mapped"]
        outcomes.append(
            (m["classification"], m["change_status"], m["completeness"], m["reason_code"])
        )
    modal, modal_count = Counter(outcomes).most_common(1)[0]
    return {
        "case_id": case["id"],
        "R": REPEAT_N,
        "warmups": WARMUP_N,
        "outcomes": [list(o) for o in outcomes],
        "modal_outcome": list(modal),
        "stable_runs": modal_count,
        "rate": modal_count / REPEAT_N,
        "gate": 1.0,
    }


def _leftover_containers() -> list[str]:
    proc = _run(["docker", "ps", "-a", "--filter", "name=k735-", "--format", "{{.Names}}"])
    return [n for n in proc.stdout.split() if n]


def main() -> int:
    if not docker_available():
        print("docker not available; cannot run engine PoC", file=sys.stderr)
        return 2
    payload = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases: list[dict] = payload["cases"]
    verify_fixture_hashes(cases)

    print(f"pulling {IMAGE_REF} ...")
    pin = pull_and_verify_pin()
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    (EVIDENCE_DIR / "pin.json").write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")

    cases_dir = EVIDENCE_DIR / "cases"
    if cases_dir.is_dir():
        for stale in cases_dir.glob("*.json"):
            stale.unlink()
    cases_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for case in cases:
        print(f"running {case['id']} ...")
        result = run_case(case)
        results.append(result)
        (cases_dir / f"{case['id']}.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )

    latency_case = next(c for c in cases if c["id"] == MEDIUM_BENCH_CASE)
    repeat_case = next(c for c in cases if c["id"] == REPEATABILITY_CASE)
    bench = run_latency_bench(latency_case)
    repeat = run_repeatability(repeat_case)
    bench["repeatability"] = repeat
    (EVIDENCE_DIR / "latency.json").write_text(json.dumps(bench, indent=2) + "\n", encoding="utf-8")

    leftovers = _leftover_containers()
    summary = {
        "engine_runtime": True,
        "synthetic_contract_tests": False,
        "case_count": len(results),
        "engine_invoked": sum(1 for r in results if r["engine_invoked"]),
        "precheck_rejected": sum(1 for r in results if r["precheck_reason"]),
        "pin": pin,
        "latency_case_id": MEDIUM_BENCH_CASE,
        "latency_p95_ms": bench["p95_ms"],
        "p95_method": "nearest_rank_ceil",
        "repeatability_case_id": REPEATABILITY_CASE,
        "repeatability_rate": repeat["rate"],
        "leftover_containers": leftovers,
    }
    (EVIDENCE_DIR / "run_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(results)} evidence files under {EVIDENCE_DIR}")
    if leftovers:
        print(f"leftover containers: {leftovers}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
