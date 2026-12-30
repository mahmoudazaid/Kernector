"""#599 consumers must resolve ShopNova via the shared dataset (#734)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from shared.loaders.dataset import (
    DatasetIntegrityError,
    load_shopnova_v1,
    require_approved_corpus,
)
from shared.loaders.prediction import load_prediction_cases
from shared.validation.packages import (
    assert_manifest_hashes,
    assert_not_frozen_without_approval,
    load_json,
    sha256_file,
    validate_package,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
SPIKE = EVAL_ROOT / "spikes" / "599"
DATASET_REF = SPIKE / "dataset_ref.json"
SHN_RE = re.compile(r"SHN-\d+")
EXPECTED_OBSERVED = "216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195"
DRIFT_STATUS = "corpus_hash_drift_awaiting_reapproval"
REMOVED_DUPES = (
    "corpus.json",
    "attachment_manifest.json",
    "domain_glossary.json",
    "shopnova_users.json",
)
SPIKE_SOURCE_HASHES = {
    "rag_cases.json": "9ccf4500322d8744a7715ca9d5d37dfc9867f546511bba8751c1bf4fe6e1a459",
    "rag_gold_labels.json": "af9ea09205186c918ad4b21e90087b05d721f96038dddf1e88ac1e97e9bd3ec6",
    "test_design_cases.json": "4ed33d866e38d168653cfc64404f0ecdd5b49324c5a943577807a4e4f33edc77",
    "test_design_gold_labels.json": "837310215e7d80f97976ef4ba3a165a0a66b4eb465a39b2aaccd07cfed2de938",
    "judge_calibration_cases.json": "7c4ac6c0a78eb2e2520b42285263914a037cd76261c55a543c1c8abe47225261",
}
DRAFT_599_PACKAGES = (
    "rag/shopnova_599",
    "test_design",
    "judge_calibration",
)
LEGACY_ACTIVE_ROOTS = (
    "corpus.json",
    "cases.json",
    "human_review.md",
    "schema",
    "baselines",
)


def _load_ref() -> dict:
    assert DATASET_REF.is_file(), "missing dataset_ref.json"
    return json.loads(DATASET_REF.read_text(encoding="utf-8"))


def _shared_root(ref: dict) -> Path:
    rel = ref["shared_dataset_path"]
    root = REPO_ROOT / rel
    assert root.is_dir(), f"shared dataset missing: {rel}"
    return root


def test_dataset_ref_points_at_shopnova_v1() -> None:
    ref = _load_ref()
    assert ref["shared_dataset_id"] == "kernector.datasets.shopnova.v1"
    assert ref["shared_dataset_path"] == "data/eval/datasets/shopnova/v1"
    assert ref["integrity_status"] == DRIFT_STATUS
    assert ref["observed_corpus_sha256"] == EXPECTED_OBSERVED


def test_shared_corpus_hash_matches_ref_and_meta() -> None:
    ref = _load_ref()
    root = _shared_root(ref)
    corpus_path = root / "corpus.json"
    meta = json.loads((root / "dataset_meta.json").read_text(encoding="utf-8"))
    sha = hashlib.sha256(corpus_path.read_bytes()).hexdigest()
    assert sha == EXPECTED_OBSERVED
    assert sha == ref["observed_corpus_sha256"]
    assert sha == meta["corpus_sha256"]
    assert meta["integrity_status"] == DRIFT_STATUS
    assert len(json.loads(corpus_path.read_text(encoding="utf-8"))) == 589


def test_spike_no_longer_duplicates_shared_dataset() -> None:
    for name in REMOVED_DUPES:
        assert not (SPIKE / name).exists(), f"duplicate dataset file remains: {name}"
    assert not (SPIKE / "attachments").exists(), "duplicate attachments/ remains"


def test_599_case_source_ids_resolve_against_shared_corpus() -> None:
    ref = _load_ref()
    corpus = json.loads((_shared_root(ref) / "corpus.json").read_text(encoding="utf-8"))
    ids = {str(item["source_id"]) for item in corpus if isinstance(item, dict)}

    missing: list[str] = []

    td = json.loads((SPIKE / "test_design_cases.json").read_text(encoding="utf-8"))
    for case in td:
        for sid in case.get("source_ids") or []:
            if sid not in ids:
                missing.append(f"{case.get('case_id')}:{sid}")

    gold = json.loads((SPIKE / "rag_gold_labels.json").read_text(encoding="utf-8"))
    for case in gold:
        for ev in case.get("evidence") or []:
            if not isinstance(ev, dict):
                continue
            sid = ev.get("source_id")
            if sid and sid not in ids:
                missing.append(f"{case.get('case_id')}:{sid}")

    rag = json.loads((SPIKE / "rag_cases.json").read_text(encoding="utf-8"))
    for case in rag:
        for sid in SHN_RE.findall(case.get("query") or ""):
            if sid not in ids:
                missing.append(f"{case.get('case_id')}:query:{sid}")

    calib = json.loads(
        (SPIKE / "judge_calibration_cases.json").read_text(encoding="utf-8")
    )
    for case in calib if isinstance(calib, list) else calib.get("cases", []):
        if not isinstance(case, dict):
            continue
        blob = json.dumps(case)
        for sid in SHN_RE.findall(blob):
            if sid not in ids:
                missing.append(f"calib:{case.get('case_id')}:{sid}")

    assert missing == []


def test_rag_gold_attachment_paths_resolve() -> None:
    ref = _load_ref()
    root = _shared_root(ref)
    gold = json.loads((SPIKE / "rag_gold_labels.json").read_text(encoding="utf-8"))
    missing: list[str] = []
    for case in gold:
        for ev in case.get("evidence") or []:
            if not isinstance(ev, dict):
                continue
            for key in ("attachment", "path", "attachment_path", "file"):
                rel = ev.get(key)
                if not rel:
                    continue
                if not (root / rel).is_file():
                    missing.append(f"{case.get('case_id')}:{rel}")
    assert missing == []


def test_attachment_manifest_sha256_match_shared_files() -> None:
    ref = _load_ref()
    root = _shared_root(ref)
    manifest = json.loads(
        (root / "attachment_manifest.json").read_text(encoding="utf-8")
    )
    mismatches: list[str] = []
    for att in manifest.get("attachments") or []:
        rel = att.get("path")
        expected = att.get("sha256")
        if not rel or not expected:
            continue
        path = root / rel
        assert path.is_file(), f"missing attachment: {rel}"
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != expected:
            mismatches.append(rel)
    assert mismatches == []


def test_spike_owned_eval_artifacts_preserved() -> None:
    required = (
        "PROTOCOL.md",
        "decision_matrix.json",
        "model_config.json",
        "judge_prompts.json",
        "evaluation_rubrics.json",
        "judge_calibration_cases.json",
        "rag_cases.json",
        "rag_gold_labels.json",
        "test_design_cases.json",
        "test_design_gold_labels.json",
        "routing_cases.json",
        "RESULTS_STATUS.md",
        "dataset_ref.json",
    )
    missing = [name for name in required if not (SPIKE / name).is_file()]
    assert missing == []


def test_no_circular_dependency_on_734_contracts() -> None:
    """#599 regression must not import #734 CIA contract packages."""
    this_dir = Path(__file__).resolve().parent
    offenders: list[str] = []
    # Build forbidden snippets without embedding them as contiguous literals here.
    forbidden = (
        "from " + "contracts",
        "import " + "contracts",
        "data.eval.spikes." + "734",
        "spikes/" + "734/contracts",
    )
    import_line = re.compile(r"^\s*(from|import)\s+contracts(\.|$|\s)", re.M)
    for path in this_dir.rglob("*.py"):
        if path.name == Path(__file__).name:
            # Skip this guard file; it intentionally mentions forbidden tokens.
            continue
        text = path.read_text(encoding="utf-8")
        if import_line.search(text) or any(token in text for token in forbidden):
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == []


def test_shared_loader_resolves_shopnova_and_fail_closes_on_drift() -> None:
    dataset = load_shopnova_v1()
    assert dataset.corpus_sha256 == EXPECTED_OBSERVED
    assert dataset.integrity_status == DRIFT_STATUS
    assert len(dataset.corpus) == 589
    with pytest.raises(DatasetIntegrityError, match="corpus_hash_drift"):
        require_approved_corpus(dataset)


def test_legacy_active_eval_roots_are_absent() -> None:
    present_names = {path.name for path in EVAL_ROOT.iterdir()}
    leftovers = [name for name in LEGACY_ACTIVE_ROOTS if name in present_names]
    assert leftovers == []
    corpora = sorted(
        path.relative_to(EVAL_ROOT).as_posix()
        for path in EVAL_ROOT.rglob("corpus.json")
    )
    assert corpora == [
        "datasets/rag/v1/corpus.json",
        "datasets/shopnova/v1/corpus.json",
    ]


def test_spike_copies_remain_while_protocol_is_draft() -> None:
    protocol = (SPIKE / "PROTOCOL.md").read_text(encoding="utf-8")
    assert "Draft, not frozen" in protocol
    assert "ready_for_vendor_poc_compare:** false" in protocol
    for name, expected in SPIKE_SOURCE_HASHES.items():
        assert sha256_file(SPIKE / name) == expected


def test_draft_packages_reconcile_with_spike_copies() -> None:
    rag_cases = load_json(SPIKE / "rag_cases.json")
    rag_gold = load_json(SPIKE / "rag_gold_labels.json")
    rag_pkg = load_json(
        EVAL_ROOT / "benchmarks" / "rag" / "shopnova_599" / "cases.json"
    )
    rag_gt = load_json(
        EVAL_ROOT / "benchmarks" / "rag" / "shopnova_599" / "ground_truth.json"
    )
    assert rag_pkg["cases"] == rag_cases
    assert rag_gt["cases"] == rag_gold
    assert rag_pkg["source_sha256"] == SPIKE_SOURCE_HASHES["rag_cases.json"]
    assert rag_gt["source_sha256"] == SPIKE_SOURCE_HASHES["rag_gold_labels.json"]
    assert [case["case_id"] for case in rag_pkg["cases"]] == [
        case["case_id"] for case in rag_cases
    ]

    td_cases = load_json(SPIKE / "test_design_cases.json")
    td_gold = load_json(SPIKE / "test_design_gold_labels.json")
    td_pkg = load_json(EVAL_ROOT / "benchmarks" / "test_design" / "cases.json")
    td_gt = load_json(EVAL_ROOT / "benchmarks" / "test_design" / "ground_truth.json")
    assert [case["case_id"] for case in td_pkg["cases"]] == [
        case["case_id"] for case in td_cases
    ]
    assert td_pkg["source_sha256"] == SPIKE_SOURCE_HASHES["test_design_cases.json"]
    assert td_gt["source_sha256"] == SPIKE_SOURCE_HASHES["test_design_gold_labels.json"]
    assert [case["case_id"] for case in td_gt["cases"]] == [
        case["case_id"] for case in td_gold
    ]
    legacy_outcomes = {
        item["case_id"]: item["expected_outcome"]
        for item in td_gt["legacy_expected_outcomes"]
    }
    for case in td_cases:
        assert "expected_outcome" not in next(
            item for item in td_pkg["cases"] if item["case_id"] == case["case_id"]
        )
        assert legacy_outcomes[case["case_id"]] == case["expected_outcome"]

    jc_cases = load_json(SPIKE / "judge_calibration_cases.json")
    jc_pkg = load_json(EVAL_ROOT / "benchmarks" / "judge_calibration" / "cases.json")
    jc_gt = load_json(
        EVAL_ROOT / "benchmarks" / "judge_calibration" / "ground_truth.json"
    )
    assert [case["case_id"] for case in jc_pkg["cases"]] == [
        case["case_id"] for case in jc_cases
    ]
    assert (
        jc_pkg["source_sha256"] == SPIKE_SOURCE_HASHES["judge_calibration_cases.json"]
    )
    assert jc_gt["source_sha256"] == SPIKE_SOURCE_HASHES["judge_calibration_cases.json"]
    assert jc_pkg["case_count"] == 30
    assert jc_pkg["protocol_required_case_count"] == 800
    gold_by_id = {case["case_id"]: case for case in jc_gt["cases"]}
    for case in jc_cases:
        pred = next(
            item for item in jc_pkg["cases"] if item["case_id"] == case["case_id"]
        )
        assert "expected_human_labels" not in pred
        assert "human_label_rationale" not in pred
        assert (
            gold_by_id[case["case_id"]]["expected_human_labels"]
            == case["expected_human_labels"]
        )
        assert (
            gold_by_id[case["case_id"]]["human_label_rationale"]
            == case["human_label_rationale"]
        )


def test_599_draft_packages_remain_unfrozen_and_hash_valid() -> None:
    for relative in DRAFT_599_PACKAGES:
        package_dir = EVAL_ROOT / "benchmarks" / relative
        validate_package(EVAL_ROOT, relative)
        assert_manifest_hashes(package_dir)
        assert_not_frozen_without_approval(package_dir)
        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            payload = load_json(package_dir / name)
            assert payload["approval_status"] == "draft"
            assert payload["frozen"] is False
            assert payload["dual_reviewed"] is False
            assert payload["dataset_integrity_status"] == DRIFT_STATUS
            assert payload["dataset_sha256"] == EXPECTED_OBSERVED
        cases = load_prediction_cases(package_dir)
        assert cases


def test_102_106_rag_suite_stays_independent_of_599_drafts() -> None:
    rag_cases = load_json(EVAL_ROOT / "benchmarks" / "rag" / "cases.json")
    rag_gt = load_json(EVAL_ROOT / "benchmarks" / "rag" / "ground_truth.json")
    draft = load_json(EVAL_ROOT / "benchmarks" / "rag" / "shopnova_599" / "cases.json")
    rag_ids = {case["id"] for case in rag_cases["cases"]}
    draft_ids = {case["case_id"] for case in draft["cases"]}
    assert len(rag_cases["cases"]) == 9
    assert len(rag_gt["cases"]) == 8
    assert rag_gt["approval_status"] == "committed_suite"
    assert rag_ids.isdisjoint(draft_ids)
    rag_manifest = load_json(EVAL_ROOT / "benchmarks" / "rag" / "manifest.json")
    assert rag_manifest["independent_of"] == "benchmarks/rag/shopnova_599"
