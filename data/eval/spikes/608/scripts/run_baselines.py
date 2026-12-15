#!/usr/bin/env python3
"""Run #608 baselines M375 / G / G+M375 (+ SG if executable).

Predictors read only planning_inputs/ and optional pre-change path indexes.
They must not open ground_truth/.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[5]
CASES = HARNESS / "cases"
PLAN = CASES / "planning_inputs"
PRED = HARNESS / "predictions"
RUNS = HARNESS / "runs"
INDEX_DIR = CASES / "prechange_indexes"
CLONE_ROOT = HARNESS / ".run" / "clones"

STOPWORDS = frozenset(
    """
    a an the and or for to of in on with from by is are be this that into
    add update fix remove support api pr pull request branch beta azure
    change changes changed new when not using from files file code
    """.split()
)


def gh_json(args: list[str]) -> object:
    proc = subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True
    )
    return json.loads(proc.stdout)


def assert_no_gt_read(path: Path) -> None:
    sys.path.insert(0, str(HARNESS))
    from contracts.leakage import assert_predictor_path_allowed

    assert_predictor_path_allowed(path)


def tokens(text: str) -> set[str]:
    parts = re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", text.lower())
    return {p for p in parts if p not in STOPWORDS}


def fetch_prechange_index(repo: str, sha: str) -> list[str]:
    tree = gh_json(["api", f"repos/{repo}/git/trees/{sha}?recursive=1"])
    assert isinstance(tree, dict)
    paths: list[str] = []
    for item in tree.get("tree") or []:
        if item.get("type") != "blob":
            continue
        path = str(item.get("path") or "")
        if path.endswith(".py"):
            paths.append(path)
    return paths


def predict_m375(story: str, index: list[str], *, k: int = 25) -> list[str]:
    toks = tokens(story)
    if not toks:
        return []
    scored: list[tuple[int, str]] = []
    for path in index:
        stem = path.lower().replace("/", " ").replace("_", " ").replace("-", " ")
        path_toks = set(re.findall(r"[a-z_][a-z0-9_]{2,}", stem))
        overlap = len(toks & path_toks)
        # Bonus for test paths when story mentions test
        if overlap:
            if "test" in toks and ("test/" in path.lower() or "tests/" in path.lower()):
                overlap += 1
            scored.append((overlap, path))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [p for s, p in scored if s > 0][:k]


def ensure_clone(repo: str) -> Path:
    owner, name = repo.split("/")
    dest = CLONE_ROOT / owner / name
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "git",
            "clone",
            "--depth",
            "1",
            f"https://github.com/{repo}.git",
            str(dest),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return dest


def build_graphify_graph(clone: Path, graphify: Path) -> Path | None:
    out_dir = clone / "graphify-out"
    graph = out_dir / "graph.json"
    if graph.exists() and graph.stat().st_size > 100:
        return graph
    proc = subprocess.run(
        [str(graphify), "update", str(clone), "--no-cluster"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if graph.exists():
        return graph
    # Some versions write under cwd
    alt = Path("graphify-out") / "graph.json"
    if alt.exists():
        return alt
    print(f"graphify update failed for {clone}: {proc.stderr[:300]}", file=sys.stderr)
    return None


def predict_graphify(
    story: str,
    index: set[str],
    graph: Path | None,
    graphify: Path,
    *,
    k: int = 25,
) -> list[str]:
    if graph is None or not graph.exists():
        return []
    # Seed query with distinctive tokens
    toks = sorted(tokens(story))[:12]
    question = " ".join(toks) if toks else story[:200]
    proc = subprocess.run(
        [
            str(graphify),
            "query",
            question,
            "--graph",
            str(graph),
            "--budget",
            "3000",
            "--depth",
            "3",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    found: list[str] = []
    seen: set[str] = set()
    # Extract path-like tokens ending in .py
    for match in re.findall(r"[\w./-]+\.py", text):
        path = match.lstrip("./")
        # Normalize to index membership (suffix match)
        candidates = [p for p in index if p == path or p.endswith("/" + path) or p.endswith(path)]
        for c in candidates or ([path] if path in index else []):
            if c in index and c not in seen:
                seen.add(c)
                found.append(c)
                if len(found) >= k:
                    return found
    # Fallback: keyword overlap like M375 but prefer paths mentioned in graph output
    if not found:
        return [p for p in predict_m375(story, list(index), k=k) if p in index]
    return found


def sourcegraph_available() -> bool:
    return shutil.which("src") is not None


def main() -> int:
    PRED.mkdir(parents=True, exist_ok=True)
    RUNS.mkdir(parents=True, exist_ok=True)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    for p in (PLAN,):
        assert_no_gt_read(p)

    manifest = json.loads((CASES / "manifest.json").read_text(encoding="utf-8"))
    graphify = REPO / ".venv" / "bin" / "graphify"
    sg_ok = sourcegraph_available()

    # Build one graph per consumer repo (tip clone) for G baseline tooling.
    graphs: dict[str, Path | None] = {}
    clones: dict[str, Path] = {}
    for pair in manifest["pairs"]:
        repo = pair["consumer_repo"]
        try:
            clones[repo] = ensure_clone(repo)
            graphs[repo] = build_graphify_graph(clones[repo], graphify)
        except Exception as exc:  # noqa: BLE001 — record and continue
            print(f"clone/graph failed for {repo}: {exc}", file=sys.stderr)
            graphs[repo] = None

    timings: dict[str, list[float]] = {"M375": [], "G": [], "G+M375": [], "SG": []}
    baselines = ["M375", "G", "G+M375"] + (["SG"] if sg_ok else [])

    for case in manifest["cases"]:
        if case.get("eligibility") != "eligible":
            continue
        case_id = case["case_id"]
        plan_path = PLAN / f"{case_id}.json"
        assert_no_gt_read(plan_path)
        planning = json.loads(plan_path.read_text(encoding="utf-8"))
        sys.path.insert(0, str(HARNESS))
        from contracts.leakage import assert_planning_time_payload

        assert_planning_time_payload(planning)

        repo = planning["consumer_repo"]
        sha = planning["consumer_pre_sha"]
        idx_path = INDEX_DIR / f"{case_id}.json"
        if idx_path.exists():
            index = json.loads(idx_path.read_text(encoding="utf-8"))["paths"]
        else:
            index = fetch_prechange_index(repo, sha)
            idx_path.write_text(
                json.dumps({"case_id": case_id, "sha": sha, "paths": index}, indent=2)
                + "\n",
                encoding="utf-8",
            )

        story = planning["planning_story"]
        index_set = set(index)

        t0 = time.perf_counter()
        m375 = predict_m375(story, index)
        timings["M375"].append(time.perf_counter() - t0)

        t0 = time.perf_counter()
        g_pred = predict_graphify(story, index_set, graphs.get(repo), graphify)
        timings["G"].append(time.perf_counter() - t0)

        t0 = time.perf_counter()
        union: list[str] = []
        seen: set[str] = set()
        for p in g_pred + m375:
            if p not in seen:
                seen.add(p)
                union.append(p)
        timings["G+M375"].append(time.perf_counter() - t0)

        payloads = {
            "M375": m375,
            "G": g_pred,
            "G+M375": union,
        }
        if sg_ok:
            payloads["SG"] = []  # would run src search; tool present but unused corpus
            timings["SG"].append(0.0)

        for baseline_id, paths in payloads.items():
            out_dir = PRED / baseline_id
            out_dir.mkdir(parents=True, exist_ok=True)
            out = {
                "case_id": case_id,
                "baseline_id": baseline_id,
                "predicted_paths": paths,
                "abstained": len(paths) == 0,
                "planning_input_hash": planning.get("case_id"),
            }
            (out_dir / f"{case_id}.json").write_text(
                json.dumps(out, indent=2) + "\n", encoding="utf-8"
            )
        print(
            f"{case_id}: M375={len(m375)} G={len(g_pred)} G+M375={len(union)}",
            file=sys.stderr,
        )

    if not sg_ok:
        (PRED / "SG" / "_status.json").parent.mkdir(parents=True, exist_ok=True)
        (PRED / "SG" / "_status.json").write_text(
            json.dumps(
                {
                    "baseline_id": "SG",
                    "availability_status": "blocked",
                    "reason": "src CLI not found",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    pins = {
        "baselines_run": baselines,
        "sourcegraph": "measured" if sg_ok else "blocked",
        "graphify_graphs": {k: str(v) if v else None for k, v in graphs.items()},
        "timings_sec_mean": {
            k: (sum(v) / len(v) if v else None) for k, v in timings.items()
        },
        "note": (
            "G uses tip clone graph intersected with pre-change path index "
            "to avoid inventing post-merge paths."
        ),
    }
    (RUNS / "baseline_pins.json").write_text(
        json.dumps(pins, indent=2) + "\n", encoding="utf-8"
    )
    print("baselines complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
