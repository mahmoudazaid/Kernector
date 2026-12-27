"""Regression tests for immutable evaluation source snapshots."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from shared.snapshots.graphify_binding import (
    GraphifyBindingError,
    bind_graphify_index,
    detect_stale_graphify_index,
)
from shared.snapshots.source_snapshot import (
    SnapshotError,
    capture_source_snapshot,
    detect_snapshot_mutation,
    inspect_working_tree,
    sha256_file,
    verify_archive_matches_manifest,
    verify_ground_truth_source_references,
)
from shared.validation.packages import (
    PackageValidationError,
    assert_private_paths_gitignored,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
SHOPNOVA_SHA = "216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195"
CASES_SHA = "dfc691066dfe19af90804da45c4946e6953df14a196630b2f7dcc14cb2e225e4"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _init_repo(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init")
    _git(root, "config", "user.email", "eval@example.test")
    _git(root, "config", "user.name", "Eval Fixture")
    (root / "pkg").mkdir()
    (root / "pkg" / "mod.py").write_text("def committed():\n    return 1\n", encoding="utf-8")
    (root / "pkg" / "schema.json").write_text("{}\n", encoding="utf-8")
    _git(root, "add", "pkg/mod.py", "pkg/schema.json")
    _git(root, "commit", "-m", "seed")


def _capture(tmp_path: Path, source: Path) -> tuple[dict, Path, Path]:
    manifest_path = tmp_path / "manifest.json"
    archive_path = tmp_path / "source.zip"
    manifest = capture_source_snapshot(
        source_root=source,
        repo_root=source,
        snapshot_id="kernector.datasets.fixture.source_snapshot.v1",
        version="v1",
        repository_identity="fixture/app",
        manifest_path=manifest_path,
        archive_path=archive_path,
        captured_at="2026-12-27T00:00:00Z",
        archive_relative_path="datasets/private/fixture/source_snapshots/v1/source.zip",
    )
    return manifest, manifest_path, archive_path


def test_working_tree_modifications_are_detected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    (repo / "pkg" / "mod.py").write_text("def committed():\n    return 2\n", encoding="utf-8")
    status = inspect_working_tree(repo)
    assert status["working_tree_dirty"] is True
    assert "pkg/mod.py" in status["modified"]
    manifest, _, _ = _capture(tmp_path / "snap", repo)
    records = {item["path"]: item for item in manifest["files"]}
    assert records["pkg/mod.py"]["git_status"] == "modified"
    assert manifest["working_tree"]["working_tree_dirty"] is True
    assert manifest["original_git_head"] == status["git_head"]


def test_untracked_source_files_are_included(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    (repo / "pkg" / "extra.js").write_text("function extra() { return 1; }\n", encoding="utf-8")
    (repo / "pkg" / "__pycache__").mkdir()
    (repo / "pkg" / "__pycache__" / "mod.cpython-313.pyc").write_bytes(b"cache")
    (repo / ".env").write_text("SECRET=1\n", encoding="utf-8")
    manifest, _, archive = _capture(tmp_path / "snap", repo)
    paths = {item["path"] for item in manifest["files"]}
    assert "pkg/extra.js" in paths
    assert "pkg/__pycache__/mod.cpython-313.pyc" not in paths
    assert ".env" not in paths
    records = {item["path"]: item for item in manifest["files"]}
    assert records["pkg/extra.js"]["git_status"] == "untracked"
    verify_archive_matches_manifest(archive, manifest)


def test_file_hashes_match_snapshot_bytes(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    manifest, _, archive = _capture(tmp_path / "snap", repo)
    for item in manifest["files"]:
        assert item["sha256"] == sha256_file(repo / item["path"])
    verify_archive_matches_manifest(archive, manifest)
    detect_snapshot_mutation(manifest, archive_path=archive, source_root=repo)


def test_snapshot_mutation_is_detected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    manifest, _, archive = _capture(tmp_path / "snap", repo)
    (repo / "pkg" / "mod.py").write_text("def committed():\n    return 99\n", encoding="utf-8")
    with pytest.raises(SnapshotError, match="mutation"):
        detect_snapshot_mutation(manifest, source_root=repo)
    archive.write_bytes(archive.read_bytes() + b"x")
    with pytest.raises(SnapshotError, match="SHA-256"):
        verify_archive_matches_manifest(archive, manifest)


def test_missing_source_files_are_rejected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    manifest, _, archive = _capture(tmp_path / "snap", repo)
    (repo / "pkg" / "mod.py").unlink()
    with pytest.raises(SnapshotError, match="missing"):
        detect_snapshot_mutation(manifest, source_root=repo)
    verify_archive_matches_manifest(archive, manifest)


def test_existing_snapshot_cannot_be_overwritten(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    _capture(tmp_path / "snap", repo)
    with pytest.raises(SnapshotError, match="immutable"):
        _capture(tmp_path / "snap", repo)


def test_incorrect_ground_truth_source_references_are_rejected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    manifest, _, _ = _capture(tmp_path / "snap", repo)
    ground_truth = {
        "cases": [
            {
                "case_id": "FIX-1",
                "independent_source_references": [
                    {
                        "path": "pkg/missing.py",
                        "repository": "fixture",
                        "snapshot_id": manifest["snapshot_id"],
                    }
                ],
                "source_locations": [],
            }
        ]
    }
    with pytest.raises(SnapshotError, match="missing snapshot file"):
        verify_ground_truth_source_references(
            ground_truth, {"fixture": manifest}, source_roots={"fixture": repo}
        )


def test_stale_graphify_indexes_are_detected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    manifest, _, _ = _capture(tmp_path / "snap", repo)
    graph_dir = tmp_path / "graph"
    out = graph_dir / "graphify-out"
    out.mkdir(parents=True)
    (out / "graph.json").write_text("{}\n", encoding="utf-8")
    (out / "manifest.json").write_text(
        json.dumps({"pkg/mod.py": {"mtime": 1}}), encoding="utf-8"
    )
    (out / ".graphify_build.json").write_text('{"code_only": true}\n', encoding="utf-8")
    binding = bind_graphify_index(
        index_id="fixture",
        graph_dir=graph_dir,
        snapshot_manifest=manifest,
        source_root=repo,
        graphify_version="0.9.130",
    )
    assert binding["status"] == "verified_against_snapshot"
    historical = bind_graphify_index(
        index_id="fixture",
        graph_dir=graph_dir,
        snapshot_manifest=manifest,
        source_root=repo,
        graphify_version="0.9.130",
        historical=True,
    )
    assert historical["status"] == "historical_unverified"
    assert historical["historical_run_contents_proven"] is False
    (repo / "pkg" / "mod.py").write_text("def committed():\n    return 3\n", encoding="utf-8")
    stale = detect_stale_graphify_index(
        {"pkg/mod.py": {"mtime": 1}}, manifest, repo
    )
    assert stale == ["pkg/mod.py"]
    stale_binding = bind_graphify_index(
        index_id="fixture",
        graph_dir=graph_dir,
        snapshot_manifest=manifest,
        source_root=repo,
        graphify_version="0.9.130",
        historical=True,
    )
    assert stale_binding["status"] == "historical_unverified"
    assert stale_binding["historical_run_contents_proven"] is False


def test_private_source_archives_are_excluded_from_git() -> None:
    assert_private_paths_gitignored(REPO_ROOT)
    relative = "data/eval/datasets/private/shopnova/source_snapshots/v1/source.zip"
    result = subprocess.run(
        ["git", "check-ignore", "-q", relative],
        cwd=REPO_ROOT,
        check=False,
    )
    assert result.returncode == 0
    tracked = subprocess.check_output(
        ["git", "ls-files", "data/eval/datasets/private"],
        cwd=REPO_ROOT,
        text=True,
    ).splitlines()
    assert tracked == ["data/eval/datasets/private/README.md"]


def test_committed_shopnova_snapshot_manifest_is_sanitized() -> None:
    manifest_path = (
        EVAL_ROOT / "datasets" / "shopnova" / "source_snapshots" / "v1" / "manifest.json"
    )
    if not manifest_path.is_file():
        pytest.skip("ShopNova source snapshot manifest is not captured yet")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    encoded = json.dumps(manifest)
    assert "/Users/" not in encoded
    assert "data/eval/private/" not in encoded
    assert manifest["snapshot_id"] == "kernector.datasets.shopnova.source_snapshot.v1"
    assert manifest["original_git_head"] == "e582e48bf52167e8f7a43f782766b972b5d7cfec"
    assert manifest["working_tree"]["working_tree_dirty"] is True
    paths = {item["path"] for item in manifest["files"]}
    assert "shopnova/public/js/sre_list.js" in paths
    assert "shopnova/api.py" in paths
    assert "shopnova/shopnova/doctype/sn_ops_dashboard/sn_ops_dashboard.json" in paths
    statuses = {item["path"]: item["git_status"] for item in manifest["files"]}
    assert statuses["shopnova/public/js/sre_list.js"] == "untracked"
    assert statuses["shopnova/api.py"] == "modified"
    corpus = EVAL_ROOT / "datasets" / "shopnova" / "v1" / "corpus.json"
    assert sha256_file(corpus) == SHOPNOVA_SHA
    cases = EVAL_ROOT / "benchmarks" / "code_dependencies" / "cases.json"
    assert sha256_file(cases) == CASES_SHA


def test_code_dependency_ground_truth_references_snapshots() -> None:
    gt_path = EVAL_ROOT / "benchmarks" / "code_dependencies" / "ground_truth.json"
    labels = json.loads(gt_path.read_text(encoding="utf-8"))
    snapshots = labels.get("source_snapshots") or {}
    if not snapshots:
        pytest.skip("Ground Truth snapshot provenance is not updated yet")
    assert labels["frozen"] is False
    assert labels["dual_reviewed"] is False
    assert labels["approval_status"] == "draft"
    shopnova = snapshots["shopnova"]
    assert shopnova["snapshot_id"] == "kernector.datasets.shopnova.source_snapshot.v1"
    manifests = {
        "shopnova": json.loads(
            (
                EVAL_ROOT
                / "datasets"
                / "shopnova"
                / "source_snapshots"
                / "v1"
                / "manifest.json"
            ).read_text(encoding="utf-8")
        )
    }
    erpnext_manifest = (
        EVAL_ROOT / "datasets" / "erpnext" / "source_snapshots" / "v1" / "manifest.json"
    )
    if erpnext_manifest.is_file():
        manifests["erpnext"] = json.loads(erpnext_manifest.read_text(encoding="utf-8"))
    verify_ground_truth_source_references(labels, manifests)
    case_ids = [case["case_id"] for case in labels["cases"]]
    assert case_ids[0] == "SHN-187"
    assert "SHN-1056" in case_ids
    shn187 = next(case for case in labels["cases"] if case["case_id"] == "SHN-187")
    assert shn187["candidate_function_inventory"] != shn187["expected_functions"]
    assert set(shn187["expected_functions"]).issubset(set(shn187["candidate_function_inventory"]))
    sre = next(
        ref
        for ref in shn187["independent_source_references"]
        if ref["path"] == "shopnova/public/js/sre_list.js"
    )
    assert sre["git_status"] == "untracked"
    assert sre["exists_in_original_git_head"] is False
    assert sre["snapshot_sha256"]
    bindings = json.loads(
        (
            EVAL_ROOT
            / "datasets"
            / "shopnova"
            / "source_snapshots"
            / "v1"
            / "graphify_bindings.json"
        ).read_text(encoding="utf-8")
    )
    assert "/Users/" not in json.dumps(bindings)
    assert bindings["historical_run_contents_proven"] is False
    rebuilt = next(
        item
        for item in bindings["indexes"]
        if item["index_id"] == "shopnova_snapshot_v1_codeonly"
    )
    assert rebuilt["status"] == "verified_against_snapshot"
    assert rebuilt["source_snapshot_id"] == shopnova["snapshot_id"]
