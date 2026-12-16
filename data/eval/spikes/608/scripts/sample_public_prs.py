#!/usr/bin/env python3
"""Deterministic eligibility sampling for #608 (20-case freeze).

Uses GitHub API via ``gh``. Does not run predictors.
Fixed window: merged consumer PRs created 2023-01-01..2025-06-30,
sorted closed_at ascending then pr_number (documented in PROTOCOL).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]  # data/eval/spikes/608
OUT = HARNESS / "cases"

PAIRS = (
    {
        "pair_id": "pair_stripe",
        "producer_repo": "stripe/openapi",
        "consumer_repo": "stripe/stripe-python",
    },
    {
        "pair_id": "pair_openai",
        "producer_repo": "openai/openai-openapi",
        "consumer_repo": "openai/openai-python",
    },
)

PER_PAIR = 10
SEARCH_PAGE_SIZE = 30
MAX_CANDIDATES = 100

# Fixed deterministic window (producer OpenAPI repos exist; API surfaces active).
WINDOW_QUERY = "created:2023-01-01..2025-06-30"

INCLUDE_PREFIXES = (
    "stripe/",
    "openai/",
    "src/stripe/",
    "src/openai/",
    "tests/",
    "test/",
)
EXCLUDE_ONLY_PREFIXES = (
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
)


def gh_json(args: list[str]) -> object:
    proc = subprocess.run(
        ["gh", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(proc.stdout)


def list_merged_prs(repo: str) -> list[dict]:
    """List merged PRs oldest-first within the fixed window."""
    query = f"repo:{repo} is:pr is:merged {WINDOW_QUERY}"
    items: list[dict] = []
    for page in range(1, 5):
        batch = gh_json(
            [
                "api",
                f"search/issues?q={query.replace(' ', '+')}&sort=created&order=asc&per_page={SEARCH_PAGE_SIZE}&page={page}",
            ]
        )
        assert isinstance(batch, dict)
        page_items = batch.get("items") or []
        if not page_items:
            break
        items.extend(page_items)
        if len(items) >= MAX_CANDIDATES:
            break
    by_num: dict[int, dict] = {}
    for item in items:
        by_num[int(item["number"])] = item
    ordered = sorted(
        by_num.values(),
        key=lambda x: (x.get("closed_at") or x.get("created_at") or "", int(x["number"])),
    )
    return ordered[:MAX_CANDIDATES]


def pr_files(repo: str, number: int) -> list[str]:
    files = gh_json(["api", f"repos/{repo}/pulls/{number}/files?per_page=100"])
    assert isinstance(files, list)
    return [str(f["filename"]) for f in files]


def classify_files(paths: list[str]) -> tuple[bool, str | None]:
    if not paths:
        return False, "empty_diff"
    non_meta = [
        p
        for p in paths
        if not any(p.startswith(pref) or pref in p for pref in EXCLUDE_ONLY_PREFIXES)
    ]
    if not non_meta:
        return False, "docs_ci_or_meta_only"
    codeish = [p for p in non_meta if p.endswith(".py")]
    if not codeish:
        return False, "no_python_call_site_or_test"
    # Require at least one package or test python path (not only misc root scripts).
    relevant = [
        p
        for p in codeish
        if any(p.startswith(pref) for pref in INCLUDE_PREFIXES)
        or "/api" in p.lower()
        or p.startswith("tests/")
        or p.startswith("test/")
    ]
    if not relevant:
        return False, "no_api_call_site_or_test_path"
    # Exclude pure changelog/version bumps that only touch one meta file + lock.
    if len(relevant) == 0:
        return False, "no_relevant_paths"
    return True, None




# Manually reviewed PROTOCOL §3 exclusions (title keywords are unreliable for these).
# Keyed by (consumer_repo, pr_number) -> reason.
MANUAL_EXCLUSIONS: dict[tuple[str, int], str] = {
    ("stripe/stripe-python", 912): "regen_only_codegen",
    ("stripe/stripe-python", 913): "unrelated_to_producer_api_change",
    ("stripe/stripe-python", 914): "regen_only_codegen",
    ("stripe/stripe-python", 915): "regen_only_codegen",
    ("stripe/stripe-python", 917): "regen_only_codegen",
    ("stripe/stripe-python", 920): "regen_only_codegen",
    ("stripe/stripe-python", 921): "regen_only_codegen",
    ("stripe/stripe-python", 923): "revert_pr",
    ("stripe/stripe-python", 924): "regen_only_codegen",
    ("stripe/stripe-python", 931): "regen_only_codegen",
    ("stripe/stripe-python", 934): "regen_only_codegen",
    # Round-3 PROTOCOL §3 review (auto-sample still filled Stripe with these).
    ("stripe/stripe-python", 943): "unrelated_to_producer_api_change",  # merge master→beta
    ("stripe/stripe-python", 996): "unrelated_to_producer_api_change",  # streaming tests only
    ("stripe/stripe-python", 998): "unrelated_to_producer_api_change",  # deprecate test decorator
    ("stripe/stripe-python", 1008): "unrelated_to_producer_api_change",  # remove six
    ("stripe/stripe-python", 1010): "unrelated_to_producer_api_change",  # import cleanup
    ("stripe/stripe-python", 1012): "unrelated_to_producer_api_change",  # remove util.utf8
    ("openai/openai-python", 177): "unrelated_to_producer_api_change",
    ("openai/openai-python", 178): "unrelated_to_producer_api_change",
}


def exclusion_reason_for_pr(
    pr: dict, files: list[str], *, consumer_repo: str | None = None
) -> str | None:
    """PROTOCOL §3 exclusions beyond path classification."""
    number = int(pr["number"])
    repo = consumer_repo or str(pr.get("repository_url") or "")
    # Prefer explicit consumer_repo from sample_pair.
    if consumer_repo:
        manual = MANUAL_EXCLUSIONS.get((consumer_repo, number))
        if manual:
            return manual

    title = (pr.get("title") or "").strip()
    body = (pr.get("body") or "").strip()
    lower_title = title.lower()
    joined = f"{lower_title}\n{body.lower()}"

    if re.search(r"\brevert\b", lower_title) or lower_title.startswith("revert "):
        return "revert_pr"
    # Branch sync / merge-only PRs are not producer API consumer adaptations.
    if re.search(r"\bmerge\b.+\binto\b", lower_title) or re.search(
        r"\b(merge master|merge main|sync (master|main|beta))\b", joined
    ):
        return "unrelated_to_producer_api_change"
    # Codegen string often lives in the body (Stripe "API Updates" titles).
    if re.search(r"codegen for openapi", joined) or re.search(
        r"\b(openapi codegen|regenerat(e|ed|ion)|auto[- ]?generated sdk)\b", joined
    ):
        return "regen_only_codegen"
    unrelated_markers = (
        "change request logs",
        "fix some typing",
        "typing issues",
        "bump dependency",
        "chore:",
        "ci:",
        "docs:",
        "remove six",
        "deprecate",
        "cleanup",
        "clean up",
        "enable streaming tests",
    )
    if any(m in joined for m in unrelated_markers):
        return "unrelated_to_producer_api_change"
    return None


def planning_reconstructable(pr: dict) -> bool:
    body = (pr.get("body") or "").strip()
    title = (pr.get("title") or "").strip()
    if not title or len(title) < 8:
        return False
    return len(body) >= 20 or len(title) >= 16


def sample_pair(pair: dict) -> tuple[list[dict], list[dict]]:
    repo = pair["consumer_repo"]
    selected: list[dict] = []
    exclusions: list[dict] = []
    for pr in list_merged_prs(repo):
        number = int(pr["number"])
        try:
            files = pr_files(repo, number)
        except subprocess.CalledProcessError as exc:
            exclusions.append(
                {
                    "pr_number": number,
                    "pair_id": pair["pair_id"],
                    "reason": f"files_api_error:{exc.returncode}",
                }
            )
            continue
        ok, reason = classify_files(files)
        if not ok:
            exclusions.append(
                {
                    "pr_number": number,
                    "pair_id": pair["pair_id"],
                    "reason": reason,
                }
            )
            continue
        protocol_reason = exclusion_reason_for_pr(pr, files, consumer_repo=repo)
        if protocol_reason:
            exclusions.append(
                {
                    "pr_number": number,
                    "pair_id": pair["pair_id"],
                    "reason": protocol_reason,
                    "pr_title": pr.get("title"),
                }
            )
            continue
        if not planning_reconstructable(pr):
            exclusions.append(
                {
                    "pr_number": number,
                    "pair_id": pair["pair_id"],
                    "reason": "planning_input_unreconstructable",
                }
            )
            continue
        selected.append(
            {
                "case_id": f"{pair['pair_id']}-{len(selected)+1:02d}",
                "pair_id": pair["pair_id"],
                "producer_repo": pair["producer_repo"],
                "consumer_repo": repo,
                "pr_number": number,
                "pr_url": f"https://github.com/{repo}/pull/{number}",
                "eligibility": "eligible",
                "planning_input_reconstructable": True,
                "pr_title": pr.get("title"),
                "merged_at": pr.get("closed_at") or pr.get("updated_at"),
                "candidate_files": files,
            }
        )
        if len(selected) >= PER_PAIR:
            break
    return selected, exclusions


def main() -> int:
    all_cases: list[dict] = []
    all_exclusions: list[dict] = []
    for pair in PAIRS:
        cases, exclusions = sample_pair(pair)
        all_cases.extend(cases)
        all_exclusions.extend(exclusions)
        print(
            f"{pair['pair_id']}: selected={len(cases)} excluded={len(exclusions)}",
            file=sys.stderr,
        )

    # Never auto-freeze: PROTOCOL §3 requires a human review of every case
    # (codegen/merge/cleanup exclusions are incomplete heuristics). Flip to
    # frozen by hand after review, same as ground-truth dual review.
    status = "draft"
    manifest = {
        "status": status,
        "pairs": list(PAIRS),
        "sampling_window": {
            "query": WINDOW_QUERY,
            "sort": "closed_at_asc_then_pr_number",
            "source": "gh_search_issues_is_pr_is_merged",
            "per_pair_target": PER_PAIR,
            "max_candidates_per_pair": MAX_CANDIDATES,
        },
        "cases": all_cases,
        "exclusions": all_exclusions[:200],
        "notes": (
            "Always written as draft. Freeze by hand after checking every case "
            "against PROTOCOL §3; GT curated separately from candidate_files. "
            "Window starts 2023 so producer OpenAPI repos exist for pair realism. "
            "Stripe pair is codegen-heavy — consider a replacement pair if "
            "hand-written API adaptations stay scarce."
        ),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path} status={status} eligible={len(all_cases)}")
    return 0 if len(all_cases) == 20 else 1


if __name__ == "__main__":
    raise SystemExit(main())
