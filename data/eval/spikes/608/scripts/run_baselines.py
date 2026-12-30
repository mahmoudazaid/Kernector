#!/usr/bin/env python3
"""Run #608 baselines FO / G / G+FO (+ SG only when a real search runs).

Predictors read only planning_inputs/ and optional pre-change path indexes.
They must not open ground_truth/.

Graphs are built per case at ``consumer_pre_sha`` (PROTOCOL §4), not tip.
FO is filename-overlap only — not the #375 production matchers.
"""

from __future__ import annotations

import hashlib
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
GRAPH_ROOT = HARNESS / ".run" / "graphs"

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
    from spike608_contracts.leakage import assert_predictor_path_allowed

    assert_predictor_path_allowed(path)


def tokens(text: str) -> set[str]:
    parts = re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", text.lower())
    return {p for p in parts if p not in STOPWORDS}


def planning_input_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def predict_filename_overlap(story: str, index: list[str], *, k: int = 25) -> list[str]:
    """Filename token overlap heuristic — not packs/software_delivery matchers."""
    toks = tokens(story)
    if not toks:
        return []
    scored: list[tuple[int, str]] = []
    for path in index:
        stem = path.lower().replace("/", " ").replace("_", " ").replace("-", " ")
        path_toks = set(re.findall(r"[a-z_][a-z0-9_]{2,}", stem))
        overlap = len(toks & path_toks)
        if overlap:
            if "test" in toks and ("test/" in path.lower() or "tests/" in path.lower()):
                overlap += 1
            scored.append((overlap, path))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [p for s, p in scored if s > 0][:k]


def ensure_clone(repo: str) -> Path:
    """Full clone so historical consumer_pre_sha can be checked out."""
    owner, name = repo.split("/")
    dest = CLONE_ROOT / owner / name
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", f"https://github.com/{repo}.git", str(dest)],
        check=True,
        capture_output=True,
        text=True,
    )
    return dest


def checkout_sha(clone: Path, sha: str) -> None:
    subprocess.run(
        ["git", "-C", str(clone), "fetch", "--depth", "1", "origin", sha],
        check=False,
        capture_output=True,
        text=True,
    )
    proc = subprocess.run(
        ["git", "-C", str(clone), "checkout", "--force", sha],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        subprocess.run(
            ["git", "-C", str(clone), "fetch", "origin", sha],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "-C", str(clone), "checkout", "--force", sha],
            check=True,
            capture_output=True,
            text=True,
        )


def resolve_head_sha(clone: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(clone), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def build_graphify_graph(
    clone: Path,
    graphify: Path,
    *,
    case_id: str,
    expected_sha: str,
) -> tuple[Path | None, str | None]:
    """Build graph at the checked-out SHA; store under case-specific path."""
    GRAPH_ROOT.mkdir(parents=True, exist_ok=True)
    out_dir = GRAPH_ROOT / case_id
    out_dir.mkdir(parents=True, exist_ok=True)
    graph = out_dir / "graph.json"
    meta_path = out_dir / "meta.json"

    if graph.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("graph_sha") == expected_sha and graph.stat().st_size > 100:
            return graph, expected_sha

    clone_out = clone / "graphify-out"
    if clone_out.exists():
        shutil.rmtree(clone_out, ignore_errors=True)

    proc = subprocess.run(
        [str(graphify), "update", str(clone), "--no-cluster"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    src_graph = clone_out / "graph.json"
    if not src_graph.exists():
        alt = Path("graphify-out") / "graph.json"
        if alt.exists():
            src_graph = alt
    if not src_graph.exists():
        print(
            f"graphify update failed for {case_id}: {proc.stderr[:300]}",
            file=sys.stderr,
        )
        return None, None

    graph.write_bytes(src_graph.read_bytes())
    head = resolve_head_sha(clone)
    meta_path.write_text(
        json.dumps(
            {
                "case_id": case_id,
                "expected_sha": expected_sha,
                "graph_sha": head,
                "leakage_ok": head == expected_sha,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return graph, head


def build_query(story: str, index: list[str]) -> str:
    """Full story when short; else rarity-ranked tokens from the pre-change index."""
    stripped = story.strip()
    if len(stripped.split()) <= 40:
        return stripped[:2000]
    story_toks = tokens(story)
    if not story_toks:
        return stripped[:2000]
    df: dict[str, int] = {t: 0 for t in story_toks}
    for path in index:
        stem = path.lower().replace("/", " ").replace("_", " ").replace("-", " ")
        path_toks = set(re.findall(r"[a-z_][a-z0-9_]{2,}", stem))
        for t in story_toks & path_toks:
            df[t] += 1
    # Prefer tokens that appear in at least one path; then rarer tokens.
    ranked = sorted(story_toks, key=lambda t: (df[t] == 0, df[t], t))
    return " ".join(ranked[:24]) if ranked else stripped[:2000]


def predict_graphify(
    story: str,
    index: set[str],
    index_list: list[str],
    graph: Path | None,
    graphify: Path,
    *,
    k: int = 25,
) -> tuple[list[str], str]:
    query = build_query(story, index_list)
    if graph is None or not graph.exists():
        return [], query
    proc = subprocess.run(
        [
            str(graphify),
            "query",
            query,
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
    for match in re.findall(r"[\w./-]+\.py", text):
        path = match.lstrip("./")
        # Exact path first; then suffix with a path-separator boundary only.
        candidates = [p for p in index_list if p == path]
        if not candidates:
            candidates = [p for p in index_list if p.endswith("/" + path)]
        for c in candidates:
            if c not in seen:
                seen.add(c)
                found.append(c)
                if len(found) >= k:
                    return found, query
    return found, query


def relpath_or_none(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return str(path.resolve().relative_to(REPO.resolve()))
    except ValueError:
        return str(path)


def main() -> int:
    PRED.mkdir(parents=True, exist_ok=True)
    RUNS.mkdir(parents=True, exist_ok=True)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    for p in (PLAN,):
        assert_no_gt_read(p)

    sys.path.insert(0, str(HARNESS))
    from spike608_contracts.leakage import assert_planning_time_payload
    from spike608_contracts.manifest import TARGET_CASE_COUNT, load_manifest

    manifest_obj = load_manifest(CASES / "manifest.json")
    if manifest_obj.status != "frozen":
        print(
            f"refusing baselines: manifest status={manifest_obj.status!r} "
            "(PROTOCOL §3 requires frozen before evaluation)",
            file=sys.stderr,
        )
        return 1
    if len(manifest_obj.eligible_cases) != TARGET_CASE_COUNT:
        print(
            f"refusing baselines: expected {TARGET_CASE_COUNT} eligible cases, "
            f"got {len(manifest_obj.eligible_cases)}",
            file=sys.stderr,
        )
        return 1

    manifest = manifest_obj.raw
    graphify = REPO / ".venv" / "bin" / "graphify"
    if not graphify.exists():
        print(f"graphify missing at {graphify}", file=sys.stderr)
        return 1

    pred_k = 25
    timings: dict[str, list[float]] = {"FO": [], "G": [], "G+FO": [], "SG": []}
    baselines = ["FO", "G", "G+FO"]
    graph_pins: dict[str, dict[str, str | bool | None]] = {}
    leakage_ok_all = True

    for case in manifest["cases"]:
        if case.get("eligibility") != "eligible":
            continue
        case_id = case["case_id"]
        plan_path = PLAN / f"{case_id}.json"
        assert_no_gt_read(plan_path)
        planning = json.loads(plan_path.read_text(encoding="utf-8"))
        assert_planning_time_payload(planning)

        repo = planning["consumer_repo"]
        sha = planning["consumer_pre_sha"]
        idx_path = INDEX_DIR / f"{case_id}.json"
        cached = (
            json.loads(idx_path.read_text(encoding="utf-8"))
            if idx_path.exists()
            else {}
        )
        if cached.get("sha") == sha:
            index = cached["paths"]
        else:
            index = fetch_prechange_index(repo, sha)
            idx_path.write_text(
                json.dumps({"case_id": case_id, "sha": sha, "paths": index}, indent=2)
                + "\n",
                encoding="utf-8",
            )

        story = planning["planning_story"]
        index_set = set(index)
        plan_hash = planning_input_sha256(plan_path)

        graph: Path | None = None
        graph_sha: str | None = None
        try:
            clone = ensure_clone(repo)
            checkout_sha(clone, sha)
            head = resolve_head_sha(clone)
            if head != sha:
                leakage_ok_all = False
                print(
                    f"{case_id}: checkout mismatch want={sha} got={head}",
                    file=sys.stderr,
                )
            graph, graph_sha = build_graphify_graph(
                clone, graphify, case_id=case_id, expected_sha=sha
            )
            if graph_sha != sha:
                leakage_ok_all = False
        except Exception as exc:  # noqa: BLE001
            leakage_ok_all = False
            print(f"{case_id}: clone/graph failed: {exc}", file=sys.stderr)

        graph_pins[case_id] = {
            "consumer_pre_sha": sha,
            "graph_sha": graph_sha,
            "leakage_ok": graph_sha == sha if graph_sha else False,
            "graph_path": relpath_or_none(graph),
        }

        case_k = min(pred_k, len(index)) if index else 0

        t0 = time.perf_counter()
        fo_pred = predict_filename_overlap(story, index, k=case_k)
        timings["FO"].append(time.perf_counter() - t0)

        t0 = time.perf_counter()
        g_pred, query = predict_graphify(
            story, index_set, index, graph, graphify, k=case_k
        )
        timings["G"].append(time.perf_counter() - t0)

        t0 = time.perf_counter()
        union: list[str] = []
        seen: set[str] = set()
        for p in g_pred + fo_pred:
            if p not in seen:
                seen.add(p)
                union.append(p)
            if len(union) >= case_k:
                break
        timings["G+FO"].append(time.perf_counter() - t0)

        payloads = {
            "FO": fo_pred,
            "G": g_pred,
            "G+FO": union,
        }

        for baseline_id, paths in payloads.items():
            out_dir = PRED / baseline_id
            out_dir.mkdir(parents=True, exist_ok=True)
            out = {
                "case_id": case_id,
                "baseline_id": baseline_id,
                "predicted_paths": paths,
                "abstained": len(paths) == 0,
                "planning_input_hash": plan_hash,
                "query": query if baseline_id in {"G", "G+FO"} else None,
                "graph_sha": graph_sha,
            }
            (out_dir / f"{case_id}.json").write_text(
                json.dumps(out, indent=2) + "\n", encoding="utf-8"
            )
        print(
            f"{case_id}: FO={len(fo_pred)} G={len(g_pred)} G+FO={len(union)} "
            f"leakage_ok={graph_pins[case_id]['leakage_ok']}",
            file=sys.stderr,
        )

    (PRED / "SG").mkdir(parents=True, exist_ok=True)
    (PRED / "SG" / "_status.json").write_text(
        json.dumps(
            {
                "baseline_id": "SG",
                "availability_status": "blocked",
                "reason": (
                    "Sourcegraph search not implemented for this corpus; "
                    "do not invent scores even if `src` is installed"
                ),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    graphs_ok = [
        v for v in graph_pins.values() if v.get("graph_path") and v.get("leakage_ok")
    ]
    pins = {
        "baselines_run": baselines,
        "sourcegraph": "blocked",
        "graphify_graphs": graph_pins,
        "prediction_path_cap_k": pred_k,
        "leakage_controls_green": (
            leakage_ok_all
            and len(graph_pins) > 0
            and len(graphs_ok) == len(graph_pins)
            and all(bool(v.get("leakage_ok")) for v in graph_pins.values())
        ),
        "timings_sec_mean": {
            k: (sum(v) / len(v) if v else None) for k, v in timings.items()
        },
        "note": (
            "G builds one graph per case at consumer_pre_sha. "
            "FO is filename-overlap only (#375 matchers not measured). "
            "G abstains when Graphify returns no paths. "
            f"FO/G/G+FO each capped at k={pred_k}."
        ),
    }
    (RUNS / "baseline_pins.json").write_text(
        json.dumps(pins, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "baselines_complete": True,
                "leakage_controls_green": pins["leakage_controls_green"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
