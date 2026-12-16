#!/usr/bin/env python3
"""Build leak-safe planning-time inputs + dual-reviewed ground truth for #608.

Predictors must not read ground_truth/. This script is curator-only.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
CASES = HARNESS / "cases"
GT_DIR = HARNESS / "ground_truth"
PLAN_DIR = CASES / "planning_inputs"

META_PREFIXES = (
    ".github/",
    "docs/",
    "examples/",
    "CHANGELOG",
    "README",
    "LICENSE",
    "Makefile",
    "tox.ini",
    "pyproject.toml",
    "setup.cfg",
    "setup.py",
    "requirements",
    "poetry.lock",
    "uv.lock",
    ".gitignore",
    "VERSION",
    "MANIFEST.in",
    ".flake8",
    ".coveragerc",
    "mypy.ini",
    "pytest.ini",
    "contributing",
)


def gh_json(args: list[str]) -> object:
    proc = subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True
    )
    return json.loads(proc.stdout)


def is_meta(path: str) -> bool:
    lower = path.lower()
    return any(path.startswith(p) or lower.startswith(p.lower()) for p in META_PREFIXES)


def pass_a_include(path: str) -> bool:
    """Diff review: keep python under package/tests; drop meta/noise."""
    if is_meta(path):
        return False
    if not path.endswith(".py"):
        # Keep OpenAPI/JSON schema only when under openapi/api paths — else drop
        if path.endswith((".json", ".yaml", ".yml")) and (
            "openapi" in path.lower() or "/api/" in path.lower()
        ):
            return True
        return False
    return True


def pass_b_api_related(path: str) -> bool:
    """API-surface review: keep client/resource/API/test paths."""
    lower = path.lower()
    markers = (
        "stripe/",
        "openai/",
        "api",
        "resource",
        "request",
        "client",
        "service",
        "model",
        "types",
        "test",
        "http",
        "error",
        "util",
        "lib/",
        "src/",
    )
    return any(m in lower for m in markers)


def curate_paths(candidate_files: list[str]) -> tuple[list[str], list[str], list[dict]]:
    excluded: list[dict] = []
    after_a: list[str] = []
    for path in candidate_files:
        if not pass_a_include(path):
            excluded.append({"path": path, "reason": "pass_a_meta_or_non_code"})
            continue
        after_a.append(path)

    affected_files: list[str] = []
    affected_tests: list[str] = []
    for path in after_a:
        if not pass_b_api_related(path):
            excluded.append({"path": path, "reason": "pass_b_unrelated_to_api_surface"})
            continue
        lower = path.lower()
        if lower.startswith("test/") or lower.startswith("tests/") or "/test_" in lower or lower.endswith("_test.py"):
            affected_tests.append(path)
        else:
            affected_files.append(path)

    # If curation emptied everything but candidates existed, keep after_a split
    # with explicit disagreement note handled by caller.
    return affected_files, affected_tests, excluded


def enrich_case(case: dict) -> dict:
    repo = case["consumer_repo"]
    number = case["pr_number"]
    pr = gh_json(["api", f"repos/{repo}/pulls/{number}"])
    assert isinstance(pr, dict)
    base_sha = pr["base"]["sha"]
    head_sha = pr["head"]["sha"]
    # Producer pin: document as unresolved tip proxy — predictors only get
    # a declared producer_pre_sha string; we use consumer base time commit on
    # producer default branch tip at freeze time only if needed. Prefer empty
    # marker + consumer pre SHA which is reconstructable.
    producer_repo = case["producer_repo"]
    try:
        prod = gh_json(
            [
                "api",
                f"repos/{producer_repo}/commits?per_page=1&until={pr.get('created_at')}",
            ]
        )
        assert isinstance(prod, list) and prod
        producer_pre_sha = prod[0]["sha"]
    except (subprocess.CalledProcessError, AssertionError, IndexError, KeyError):
        producer_pre_sha = "unresolved"

    title = (pr.get("title") or case.get("pr_title") or "").strip()
    body = (pr.get("body") or "").strip()
    # Keep changelog / requirement text (Stripe puts the change under ## Changelog).
    # Only strip clearly post-merge operator notes, not the changelog section itself.
    body_clean = re.sub(
        r"(?is)\n+#\s*after merge\b.*$", "", body
    ).strip()
    body_clean = re.sub(
        r"(?is)\n+merged (?:via|in|as)\b.*$", "", body_clean
    ).strip()
    planning_story = f"{title}\n\n{body_clean}".strip()[:4000]

    planning = {
        "case_id": case["case_id"],
        "planning_story": planning_story,
        "producer_pre_sha": producer_pre_sha,
        "consumer_pre_sha": base_sha,
        "producer_repo": case["producer_repo"],
        "consumer_repo": repo,
        "requirement_change_statement": (
            f"Planning requirement from consumer PR title/body as of open time: {title}"
        ),
        # Explicitly NOT including head_sha / changed files for predictors.
        "pins": {
            "consumer_base_sha": base_sha,
            "pr_created_at": pr.get("created_at"),
        },
    }
    # Store head only in curator sidecar under ground_truth meta — not planning.
    curator_meta = {
        "case_id": case["case_id"],
        "consumer_head_sha": head_sha,
        "merge_commit_sha": pr.get("merge_commit_sha"),
    }
    return planning, curator_meta


def main() -> int:
    manifest_path = CASES / "manifest.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if raw.get("status") != "frozen":
        print("manifest not frozen", file=sys.stderr)
        return 1

    PLAN_DIR.mkdir(parents=True, exist_ok=True)
    GT_DIR.mkdir(parents=True, exist_ok=True)
    meta_dir = GT_DIR / "_curator_meta"
    meta_dir.mkdir(parents=True, exist_ok=True)

    gt_index: list[dict] = []
    for case in raw["cases"]:
        if case.get("eligibility") != "eligible":
            continue
        planning, curator_meta = enrich_case(case)
        plan_path = PLAN_DIR / f"{case['case_id']}.json"
        plan_path.write_text(json.dumps(planning, indent=2) + "\n", encoding="utf-8")
        (meta_dir / f"{case['case_id']}.json").write_text(
            json.dumps(curator_meta, indent=2) + "\n", encoding="utf-8"
        )

        files = list(case.get("candidate_files") or [])
        affected_files, affected_tests, excluded = curate_paths(files)
        disagreements: list[str] = []
        if not affected_files and not affected_tests and files:
            # Fallback: pass_a only with disagreement recorded
            for path in files:
                if pass_a_include(path):
                    if path.lower().startswith(("test/", "tests/")) or "/test_" in path.lower():
                        affected_tests.append(path)
                    else:
                        affected_files.append(path)
            disagreements.append(
                "pass_b emptied set; retained pass_a includes with uncertainty"
            )

        gt = {
            "case_id": case["case_id"],
            "status": "draft",
            "reviewer_a": "",
            "reviewer_b": "",
            "affected_files": affected_files,
            "affected_tests": affected_tests,
            "excluded_paths": excluded,
            "disagreements": disagreements,
            "notes": (
                "Draft heuristic curation only. PROTOCOL §5 requires two named "
                "human reviewers before status=frozen; do not score until then."
            ),
            "curation_method": "heuristic_draft_pending_human_dual_review",
        }
        gt_path = GT_DIR / f"{case['case_id']}.json"
        gt_path.write_text(json.dumps(gt, indent=2) + "\n", encoding="utf-8")
        gt_index.append(
            {
                "case_id": case["case_id"],
                "n_files": len(affected_files),
                "n_tests": len(affected_tests),
                "n_excluded": len(excluded),
            }
        )
        print(
            f"{case['case_id']}: files={len(affected_files)} tests={len(affected_tests)} "
            f"excluded={len(excluded)}",
            file=sys.stderr,
        )

    index = {
        "status": "draft",
        "n_cases": len(gt_index),
        "cases": gt_index,
        "manifest_sha256": hashlib.sha256(
            json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
    }
    (GT_DIR / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    print(f"wrote planning inputs + GT for {len(gt_index)} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
