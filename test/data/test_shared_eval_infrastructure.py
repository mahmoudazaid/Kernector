"""Shared evaluation layout, hashes, and RAG input/label split."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from composition.evaluate import (
    EVAL_CASES_PATH,
    EVAL_CORPUS_PATH,
    EVAL_GT_PATH,
    load_eval_cases,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
SHOPNOVA_CORPUS = EVAL_ROOT / "datasets" / "shopnova" / "v1" / "corpus.json"
RAG_CORPUS = EVAL_ROOT / "datasets" / "rag" / "v1" / "corpus.json"
RAG_CASES = EVAL_ROOT / "benchmarks" / "rag" / "cases.json"
RAG_GT = EVAL_ROOT / "benchmarks" / "rag" / "ground_truth.json"

SHOPNOVA_SHA = "216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195"
RAG_SHA = "68339bc7ba109eacc589e1b4164d9363ce0df303997666bfb5142a5df21ce117"
LABEL_KEYS = {
    "expected_source_ids",
    "expected_answer_mode",
    "expected_citations",
    "expected_tool_result",
    "reference_answer",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_shared_eval_hierarchy_exists() -> None:
    required = (
        EVAL_ROOT / "datasets" / "shopnova" / "v1",
        EVAL_ROOT / "datasets" / "shopnova" / "source_snapshots" / "v1" / "manifest.json",
        EVAL_ROOT / "datasets" / "erpnext" / "source_snapshots" / "v1" / "manifest.json",
        EVAL_ROOT / "datasets" / "frappe" / "source_pins" / "v1" / "verification.json",
        EVAL_ROOT / "datasets" / "rag" / "v1",
        EVAL_ROOT / "datasets" / "openapi" / "v1",
        EVAL_ROOT / "datasets" / "private" / "README.md",
        EVAL_ROOT / "benchmarks" / "rag",
        EVAL_ROOT / "benchmarks" / "test_design" / "README.md",
        EVAL_ROOT / "benchmarks" / "judge_calibration" / "README.md",
        EVAL_ROOT / "benchmarks" / "code_dependencies" / "README.md",
        EVAL_ROOT / "benchmarks" / "change_impact" / "README.md",
        EVAL_ROOT / "benchmarks" / "api_contract" / "v1",
        EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "README.md",
        EVAL_ROOT / "REVIEW.md",
        EVAL_ROOT / "HUMAN_REVIEW.md",
        EVAL_ROOT / "HUMAN_REVIEW.csv",
        EVAL_ROOT / "shared" / "schemas",
        EVAL_ROOT / "shared" / "loaders",
        EVAL_ROOT / "shared" / "scoring",
        EVAL_ROOT / "shared" / "validation",
        EVAL_ROOT / "shared" / "reporting",
        EVAL_ROOT / "spikes",
        EVAL_ROOT / "README.md",
        EVAL_ROOT / "INVENTORY.md",
        EVAL_ROOT / "MIGRATION.md",
    )
    missing = [str(path) for path in required if not path.exists()]
    assert missing == []


def test_legacy_rag_root_files_are_removed() -> None:
    leftovers = (
        "corpus.json",
        "cases.json",
        "human_review.md",
        "schema",
        "baselines",
    )
    present_names = {path.name for path in EVAL_ROOT.iterdir()}
    present = [name for name in leftovers if name in present_names]
    assert present == []
    assert not (EVAL_ROOT / "datasets" / "openapi_public_change_eval").exists()


def test_dataset_hashes_and_shopnova_drift_are_preserved() -> None:
    meta = json.loads(
        (EVAL_ROOT / "datasets" / "shopnova" / "v1" / "dataset_meta.json").read_text(
            encoding="utf-8"
        )
    )
    assert _sha256(SHOPNOVA_CORPUS) == SHOPNOVA_SHA
    assert meta["corpus_sha256"] == SHOPNOVA_SHA
    assert meta["integrity_status"] == "corpus_hash_drift_awaiting_reapproval"
    assert _sha256(RAG_CORPUS) == RAG_SHA
    rag_meta = json.loads(
        (EVAL_ROOT / "datasets" / "rag" / "v1" / "dataset_meta.json").read_text(
            encoding="utf-8"
        )
    )
    assert rag_meta["corpus_sha256"] == RAG_SHA


def test_rag_inputs_are_separate_from_ground_truth() -> None:
    cases = json.loads(RAG_CASES.read_text(encoding="utf-8"))["cases"]
    labels = json.loads(RAG_GT.read_text(encoding="utf-8"))
    assert labels["approval_status"] == "committed_suite"
    for case in cases:
        leaked = LABEL_KEYS.intersection(case)
        assert not leaked, f"{case['id']} still contains labels {sorted(leaked)}"
    label_ids = {item["id"] for item in labels["cases"]}
    case_ids = {item["id"] for item in cases}
    assert label_ids <= case_ids
    assert "pack-off-risk" in case_ids
    assert "pack-off-risk" not in label_ids


def test_default_eval_loader_merges_ground_truth() -> None:
    assert EVAL_CORPUS_PATH == RAG_CORPUS
    assert EVAL_CASES_PATH == RAG_CASES
    assert EVAL_GT_PATH == RAG_GT
    loaded = {case.id: case for case in load_eval_cases()}
    retrieve = loaded["single-source-retrieve"]
    assert retrieve.expected_source_ids == ("checkout-retry",)
    ask = loaded["citation-provenance-ask"]
    assert ask.reference_answer
    assert loaded["pack-off-risk"].kind == "pack_off"


def test_openapi_labels_remain_non_acceptance_grade() -> None:
    dataset_meta = json.loads(
        (EVAL_ROOT / "datasets" / "openapi" / "v1" / "dataset_meta.json").read_text(
            encoding="utf-8"
        )
    )
    ground_truth = json.loads(
        (
            EVAL_ROOT / "benchmarks" / "api_contract" / "v1" / "ground_truth.json"
        ).read_text(encoding="utf-8")
    )
    assert dataset_meta["dual_reviewed"] is False
    assert dataset_meta["acceptance_grade"] is False
    assert ground_truth["dual_reviewed"] is False
    assert ground_truth["acceptance_grade"] is False
    for name, expected in dataset_meta["spec_sha256"].items():
        spec = EVAL_ROOT / "datasets" / "openapi" / "v1" / "specs" / name
        assert _sha256(spec) == expected


def test_committed_corpora_are_not_duplicated() -> None:
    corpora = sorted(EVAL_ROOT.rglob("corpus.json"))
    hashes = [_sha256(path) for path in corpora]
    assert hashes.count(SHOPNOVA_SHA) == 1
    assert hashes.count(RAG_SHA) == 1
    relative = [str(path.relative_to(EVAL_ROOT)) for path in corpora]
    assert relative == [
        "datasets/rag/v1/corpus.json",
        "datasets/shopnova/v1/corpus.json",
    ]


def test_734_contract_shim_loads_shared_dataset_module() -> None:
    eval_root = str(EVAL_ROOT)
    spike_root = str(EVAL_ROOT / "spikes" / "734")
    for path in (eval_root, spike_root):
        if path not in sys.path:
            sys.path.insert(0, path)
    from contracts.dataset import EXPECTED_OBSERVED_SHA256, load_shopnova_v1
    from shared.loaders.dataset import EXPECTED_OBSERVED_SHA256 as shared_pin

    assert EXPECTED_OBSERVED_SHA256 == shared_pin == SHOPNOVA_SHA
    dataset = load_shopnova_v1(EVAL_ROOT / "datasets" / "shopnova" / "v1")
    assert dataset.integrity_status == "corpus_hash_drift_awaiting_reapproval"


def test_draft_benchmarks_are_not_completed_suites() -> None:
    for name in (
        "test_design",
        "judge_calibration",
        "code_dependencies",
        "change_impact",
        "api_downstream_impact",
        "rag/shopnova_599",
    ):
        root = EVAL_ROOT / "benchmarks" / name
        text = (root / "README.md").read_text(encoding="utf-8")
        assert "not a completed benchmark" in text
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        assert manifest.get("frozen") in (None, False)
        assert manifest.get("dual_reviewed") in (None, False)
        assert manifest.get("approval_status") == "draft"
