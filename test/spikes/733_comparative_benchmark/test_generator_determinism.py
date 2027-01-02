"""Seam 2: generate_733_report is deterministic and offline."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import generate_to

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
PROTECTED_734 = (
    REPO
    / "data"
    / "eval"
    / "spikes"
    / "734"
    / "deliverables"
    / "733"
    / "history"
    / "previous_runs"
    / "734-t162u-20261227T113613Z"
    / "evaluation_dashboard.html",
)

REQUIRED_PATHS = (
    "README.md",
    "comparative_dashboard.html",
    "results/current_results_manifest.json",
    "results/benchmark_manifest.json",
    "results/configuration_comparison.json",
    "results/statistical_analysis.json",
    "analysis/executive_summary.md",
    "analysis/architecture_recommendations.md",
    "analysis/competitive_advantage_report.md",
    "analysis/roadmap_recommendations.md",
    "validation/acceptance_traceability.json",
    "validation/continuation_contract.json",
)

REQUIRED_SECTIONS = (
    'id="exec"',
    'id="objectives"',
    'id="datasets"',
    'id="configs"',
    'id="graphify"',
    'id="oasdiff"',
    'id="competitors"',
    'id="objvs"',
    'id="diff"',
    'id="arch"',
    'id="roadmap"',
    'id="accept"',
)


def _run_generator(dest: Path) -> None:
    generate_to(dest)


def _read(dest: Path, rel: str) -> str:
    return (dest / rel).read_text(encoding="utf-8")


def test_generator_writes_required_artifacts_without_private_bodies(tmp_path: Path) -> None:
    dest = tmp_path / "733"
    _run_generator(dest)
    for rel in REQUIRED_PATHS:
        assert (dest / rel).is_file(), f"missing {rel}"
    for path in dest.rglob("*"):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        assert "KERNECTOR_EVAL_PRIVATE_DATASET_ROOT=" not in text
        if path.suffix in {".json", ".md", ".html"}:
            assert "/Users/" not in text
    current = json.loads(_read(dest, "results/current_results_manifest.json"))
    assert current["canonical_dashboard"].endswith("comparative_dashboard.html")


def test_generator_is_deterministic_and_preserves_protected_734(
    tmp_path: Path,
) -> None:
    before_protected = {path: path.read_bytes() for path in PROTECTED_734 if path.exists()}
    before_canonical = (OUT / "comparative_dashboard.html").read_bytes()
    first = tmp_path / "first"
    second = tmp_path / "second"
    _run_generator(first)
    after_first = {rel: _read(first, rel) for rel in REQUIRED_PATHS}
    _run_generator(second)
    for rel in REQUIRED_PATHS:
        assert after_first[rel] == _read(second, rel), f"non-deterministic: {rel}"
    assert (OUT / "comparative_dashboard.html").read_bytes() == before_canonical
    for path, blob in before_protected.items():
        assert path.read_bytes() == blob


def test_current_artifacts_do_not_depend_on_history_or_private_reports(
    tmp_path: Path,
) -> None:
    dest = tmp_path / "733"
    _run_generator(dest)
    for rel in REQUIRED_PATHS:
        text = _read(dest, rel)
        assert "history/previous_runs/" not in text or rel.startswith("README")
        assert "dashboard_private.html" not in text
    current_json_names = {path.name for path in (dest / "results").glob("*.json")}
    assert current_json_names == {
        "current_results_manifest.json",
        "benchmark_manifest.json",
        "configuration_comparison.json",
        "statistical_analysis.json",
        "benchmark_execution_results.json",
    }
    validation_names = {path.name for path in (dest / "validation").glob("*.json")}
    assert "acceptance_traceability.json" in validation_names
    assert "continuation_contract.json" in validation_names
    assert "unblock_register.json" in validation_names


def test_dashboard_sections_and_inconclusive_status_after_regeneration(
    tmp_path: Path,
) -> None:
    dest = tmp_path / "733"
    _run_generator(dest)
    html = _read(dest, "comparative_dashboard.html")
    for section in REQUIRED_SECTIONS:
        assert section in html
    assert "INCONCLUSIVE" in html
    assert "N/A" in html
    comparison = json.loads(_read(dest, "results/configuration_comparison.json"))
    for config_id in ("F", "G", "G+oasdiff"):
        row = comparison["configurations"][config_id]
        assert row["measured"] is False
        assert row["precision"] is None
        assert row["recall"] is None
        assert row["f1"] is None
    for competitor_id in (f"F{i}" for i in range(1, 15)):
        row = comparison["competitor_subconfigs"][competitor_id]
        assert row["measured"] is False
        assert row["precision"] is None
    stats = json.loads(_read(dest, "results/statistical_analysis.json"))
    assert stats["status"] == "INCONCLUSIVE"
    assert stats["thresholds_relaxed"] is False
    assert stats["precision"] is None
    assert stats["f1"] is None
    manifest = json.loads(_read(dest, "results/benchmark_manifest.json"))
    assert manifest["acceptance_status"] == "INCONCLUSIVE"
    assert manifest["dual_review_capacity"] is False


def test_blocked_and_not_executed_runs_remain_visible(tmp_path: Path) -> None:
    dest = tmp_path / "733"
    _run_generator(dest)
    execution = json.loads(_read(dest, "results/benchmark_execution_results.json"))
    statuses = {
        row.get("status") for row in execution["configurations"].values()
    }
    assert statuses & {"blocked", "blocked_stub", "documentation_verified"}
    comparison = json.loads(_read(dest, "results/configuration_comparison.json"))
    assert comparison["configurations"]["F"]["status"] == "documentation_verified"
    assert comparison["configurations"]["G"]["status"] in {
        "blocked",
        "blocked_stub",
        "not_executed",
    }
    for competitor_id in (f"F{i}" for i in range(1, 15)):
        assert comparison["competitor_subconfigs"][competitor_id]["measured"] is False
