"""Scorer must refuse predictions that do not match current planning inputs."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "data" / "eval" / "spikes" / "608" / "scripts" / "score_and_decide.py"


def _load():
    spec = importlib.util.spec_from_file_location("score_and_decide_608", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_planning_input_sha256_is_file_bytes_digest(tmp_path: Path) -> None:
    mod = _load()
    plan = tmp_path / "plan.json"
    payload = {"case_id": "pair_x-01", "consumer_pre_sha": "abc123"}
    plan.write_text(json.dumps(payload), encoding="utf-8")
    assert mod.planning_input_sha256(plan) == hashlib.sha256(plan.read_bytes()).hexdigest()


@pytest.mark.parametrize("field", [None, "planning_input_hash", "graph_sha"])
def test_scorer_refuses_stale_predictions(
    field: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fails if score_and_decide drops the prediction-binding gate."""
    mod = _load()
    dirs = {"CASES": "cases", "GT_DIR": "ground_truth", "RUNS": "runs"}
    for name, sub in dirs.items():
        shutil.copytree(mod.HARNESS / sub, tmp_path / sub)
        monkeypatch.setattr(mod, name, tmp_path / sub)
    monkeypatch.setattr(mod, "PLAN", tmp_path / "cases" / "planning_inputs")
    monkeypatch.setattr(mod, "PRED", tmp_path / "predictions")
    monkeypatch.setattr(mod, "DELIVERABLES", tmp_path / "deliverables")
    monkeypatch.syspath_prepend(str(mod.HARNESS))
    from spike608_contracts.manifest import manifest_sha256

    def write(path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    manifest = json.loads((mod.CASES / "manifest.json").read_text(encoding="utf-8"))
    manifest["status"] = "frozen"
    for case in manifest["cases"]:
        case.update(eligibility="eligible", planning_input_reconstructable=True)
        name = f"{case['case_id']}.json"
        gt = json.loads((mod.GT_DIR / name).read_text(encoding="utf-8"))
        gt.update(
            status="frozen",
            reviewer_a="a",
            reviewer_b="b",
            curation_method="test",
        )
        write(mod.GT_DIR / name, gt)
        plan = mod.PLAN / name
        sha = json.loads(plan.read_text(encoding="utf-8"))["consumer_pre_sha"]
        for baseline in mod.SCORED_BASELINES:
            pred = {
                "planning_input_hash": mod.planning_input_sha256(plan),
                "graph_sha": sha,
                "predicted_paths": [],
            }
            if field and baseline == "G":
                pred[field] = "stale"
            write(mod.PRED / baseline / name, pred)
    write(mod.CASES / "manifest.json", manifest)
    index = {"status": "frozen", "manifest_sha256": manifest_sha256(manifest)}
    write(mod.GT_DIR / "index.json", index)
    write(mod.RUNS / "baseline_pins.json", {"leakage_controls_green": True})

    assert mod.main() == 0
    decision = json.loads((mod.DELIVERABLES / "decision.json").read_text(encoding="utf-8"))
    refused = any("prediction binding failed" in r for r in decision["reasons"])
    assert refused is (field is not None)
