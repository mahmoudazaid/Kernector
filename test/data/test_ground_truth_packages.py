"""Draft ground-truth package checks for shared evaluation infrastructure."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from shared.loaders.prediction import load_prediction_cases
from shared.scoring.scoring import MIN_CASES_FOR_GO
from shared.validation.packages import (
    DRAFT_PACKAGE_DIRS,
    PackageValidationError,
    assert_approved_freeze_blocked_while_drift,
    assert_case_ground_truth_consistency,
    assert_dataset_hash_refs,
    assert_manifest_hashes,
    assert_not_frozen_without_approval,
    assert_prediction_cases_have_no_labels,
    assert_private_paths_gitignored,
    assert_unique_ids,
    case_id_of,
    case_records,
    load_json,
    scoring_go_blocked_without_eligible_cases,
    sha256_file,
    validate_package,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
V1_OPENAPI_GT_SHA = "7d9c2861a023e587a11bf2a3cfd19b4758d64ed7c7df888ffcc3828110e3de01"
RAG_CASES_SHA = "9ccf4500322d8744a7715ca9d5d37dfc9867f546511bba8751c1bf4fe6e1a459"
RAG_GOLD_SHA = "af9ea09205186c918ad4b21e90087b05d721f96038dddf1e88ac1e97e9bd3ec6"


def test_shared_loader_import_is_not_circular() -> None:
    from shared.loaders.dataset import EXPECTED_OBSERVED_SHA256
    from shared.validation.packages import validate_package as imported_validate

    assert EXPECTED_OBSERVED_SHA256
    assert imported_validate is validate_package


def test_draft_packages_validate() -> None:
    for relative in DRAFT_PACKAGE_DIRS:
        validate_package(EVAL_ROOT, relative)


def test_inventory_counts_and_source_hashes() -> None:
    shopnova = json.loads(
        (EVAL_ROOT / "datasets" / "shopnova" / "v1" / "corpus.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(shopnova) == 589
    rag_599 = load_json(EVAL_ROOT / "benchmarks" / "rag" / "shopnova_599" / "cases.json")
    rag_gold = load_json(
        EVAL_ROOT / "benchmarks" / "rag" / "shopnova_599" / "ground_truth.json"
    )
    assert rag_599["source_sha256"] == RAG_CASES_SHA
    assert rag_gold["source_sha256"] == RAG_GOLD_SHA
    assert (
        load_json(EVAL_ROOT / "benchmarks" / "test_design" / "cases.json")["source_sha256"]
        == "4ed33d866e38d168653cfc64404f0ecdd5b49324c5a943577807a4e4f33edc77"
    )
    assert (
        load_json(EVAL_ROOT / "benchmarks" / "test_design" / "ground_truth.json")[
            "source_sha256"
        ]
        == "837310215e7d80f97976ef4ba3a165a0a66b4eb465a39b2aaccd07cfed2de938"
    )
    assert (
        load_json(EVAL_ROOT / "benchmarks" / "judge_calibration" / "cases.json")[
            "source_sha256"
        ]
        == "7c4ac6c0a78eb2e2520b42285263914a037cd76261c55a543c1c8abe47225261"
    )
    assert len(rag_599["cases"]) == 135
    assert len(rag_gold["cases"]) == 135
    assert len(load_json(EVAL_ROOT / "benchmarks" / "test_design" / "cases.json")["cases"]) == 30
    assert (
        len(load_json(EVAL_ROOT / "benchmarks" / "judge_calibration" / "cases.json")["cases"])
        == 30
    )
    rag_102 = load_json(EVAL_ROOT / "benchmarks" / "rag" / "cases.json")
    rag_102_gt = load_json(EVAL_ROOT / "benchmarks" / "rag" / "ground_truth.json")
    assert len(rag_102["cases"]) == 9
    assert len(rag_102_gt["cases"]) == 8
    assert rag_102_gt["approval_status"] == "committed_suite"


def test_case_ground_truth_consistency_and_duplicate_ids() -> None:
    assert_case_ground_truth_consistency(EVAL_ROOT / "benchmarks" / "code_dependencies")
    with pytest.raises(PackageValidationError, match="duplicate"):
        assert_unique_ids(["A", "A"], label="cases")


def test_dataset_references_and_content_hashes() -> None:
    assert_dataset_hash_refs(EVAL_ROOT)
    for relative in DRAFT_PACKAGE_DIRS:
        assert_manifest_hashes(EVAL_ROOT / "benchmarks" / relative)
    v1 = EVAL_ROOT / "benchmarks" / "api_contract" / "v1" / "ground_truth.json"
    assert sha256_file(v1) == V1_OPENAPI_GT_SHA


def test_prediction_loader_excludes_gold_labels() -> None:
    for relative in DRAFT_PACKAGE_DIRS:
        package_dir = EVAL_ROOT / "benchmarks" / relative
        cases = load_prediction_cases(package_dir)
        assert cases
        assert_prediction_cases_have_no_labels(package_dir)


def test_ground_truth_leakage_fails_closed(tmp_path: Path) -> None:
    source = EVAL_ROOT / "benchmarks" / "test_design"
    package = tmp_path / "test_design"
    package.mkdir()
    for name in ("cases.json", "ground_truth.json", "manifest.json"):
        package.joinpath(name).write_text(
            (source / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    cases = load_json(package / "cases.json")
    cases["cases"][0]["expected_outcome"] = "leaked"
    (package / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    with pytest.raises(PackageValidationError, match="leaks"):
        load_prediction_cases(package)


def test_approval_and_freeze_remain_blocked() -> None:
    for relative in DRAFT_PACKAGE_DIRS:
        package_dir = EVAL_ROOT / "benchmarks" / relative
        assert_not_frozen_without_approval(package_dir)
        manifest = load_json(package_dir / "manifest.json")
        assert manifest.get("frozen") in (None, False)
        assert manifest.get("dual_reviewed") in (None, False)
        assert manifest.get("gt_freeze_id") in (None, "")
    cia = load_json(EVAL_ROOT / "benchmarks" / "change_impact" / "eligibility.json")
    assert cia["eligible_core_count"] == 0
    assert cia["required_eligible_core_floor"] == 30
    assert_approved_freeze_blocked_while_drift()


def test_missing_expected_results_are_blocked_not_scored() -> None:
    labels = load_json(EVAL_ROOT / "benchmarks" / "change_impact" / "ground_truth.json")
    for item in labels["cases"]:
        assert item["review_status"] == "blocked_missing_evidence"
        assert item["eligible_core"] is False
        assert item["expected_impacted_work_items"] is None
        assert item["outcome_evidence_refs"] == []
    graphify = load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "ground_truth.json")
    assert graphify["approval_status"] == "draft"
    assert graphify["frozen"] is False
    assert graphify["dual_reviewed"] is False
    for item in graphify["cases"]:
        assert item["class_function_status"] == "proposed_pending_owner_review"
        assert item.get("reviewer_a") in ("", None)
        assert item.get("reviewer_b") in ("", None)
        if item.get("applicability") == "NOT_APPLICABLE":
            assert item["expected_classes"] == []
            assert item["expected_functions"] == []
            if item.get("applicability_status") == "unconfirmed":
                assert item["verified_non_impacted_targets"] == []
                assert item["review_status"] == "draft"
                assert "impact" in item["unknown_impacts"]["scopes"]
            else:
                assert item.get("verified_non_impacted_targets")
        else:
            if item.get("applicability") == "UNCONFIRMED":
                assert item["applicability_status"] == "unconfirmed"
                assert item["expected_impacted_source_files"] == []
                assert item["expected_classes"] == []
                assert item["expected_functions"] == []
                assert item["verified_non_impacted_targets"] == []
                assert item["review_status"] == "draft"
                assert "impact" in item["unknown_impacts"]["scopes"]
            elif item.get("case_role") == "test_evidence":
                assert item["acceptance_scoring_included"] is False
                assert item["expected_impacted_source_files"] == []
                assert item["review_status"] == "draft"
                assert item["status"] == "draft"
            elif "impact" in item["unknown_impacts"]["scopes"]:
                assert item["possible_impact"]["entities"]
                if not item["expected_impacted_source_files"]:
                    owner_needs_evidence = any(
                        entry.get("decision") == "NEEDS_EVIDENCE"
                        and entry.get("applies_to_current_labels") is True
                        for entry in item.get("review_audit_history") or []
                    )
                    if owner_needs_evidence:
                        assert item["review_status"] == "draft"
                        assert item["status"] == "draft"
                    else:
                        assert item["review_status"] == "blocked_missing_evidence"
                else:
                    assert item["review_status"] == "draft"
                    assert item["status"] == "draft"
            else:
                assert item["expected_impacted_source_files"]
                assert (
                    item["expected_classes"]
                    or item["expected_functions"]
                    or item["possible_impact"]["entities"]
                )
            missing = item.get("missing_evidence") or []
            assert "dual_review" in missing
            assert "freeze" in missing
            if item["case_id"] not in ("SHN-187", "SHN-533", "SHN-337", "SHN-1037"):
                assert "owner_review_of_proposed_labels" in missing
            assert "shopnova/public/js/sre_list.js:d" not in item["expected_functions"]
            assert all(not str(name).endswith(":d") for name in item["expected_functions"])
        for rec in item["supporting_file_paths"]:
            assert "source_sha256" not in rec
            assert "local_source_exists" not in rec


def test_private_dataset_isolation() -> None:
    assert_private_paths_gitignored(REPO_ROOT)
    controlled = load_json(EVAL_ROOT / "benchmarks" / "api_contract" / "cases.json")
    for item in controlled["controlled_mutations"]:
        assert item["candidate_spec_committed"] is False
        assert item["private_bodies_gitignored"] is True
        assert "candidate_spec" not in item


def test_scoring_compatibility_and_api_scenario_coverage() -> None:
    assert MIN_CASES_FOR_GO == 30
    assert scoring_go_blocked_without_eligible_cases(0) is True
    coverage = load_json(EVAL_ROOT / "benchmarks" / "api_contract" / "manifest.json")[
        "scenario_coverage"
    ]
    required = {
        "endpoint_removal",
        "required_parameter_addition",
        "parameter_removal",
        "response_schema_changes",
        "authentication_requirements",
        "enum_restrictions",
        "backward_compatible_additions",
        "documentation_only",
        "no_change",
    }
    assert required <= set(coverage)
    for key in required:
        assert coverage[key]
    downstream = load_json(
        EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "ground_truth.json"
    )
    assert all(item["claimed_downstream_impact"] is False for item in downstream["cases"])
    assert all(item["downstream_impact"] == "UNKNOWN" for item in downstream["cases"])
    assert all(item["unknown_is_not_true_negative"] is True for item in downstream["cases"])


def test_tuning_and_held_out_splits_are_disjoint() -> None:
    manifest = load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "manifest.json")
    tuning = set(manifest["split"]["tuning_case_ids"])
    held_out = set(manifest["split"]["held_out_case_ids"])
    assert tuning.isdisjoint(held_out)
    assert len(tuning) == 15
    assert len(held_out) == 15
    cases = {
        case_id_of(item)
        for item in case_records(
            load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "cases.json")
        )
    }
    assert cases == tuning | held_out


def test_hash_mismatch_fails_closed(tmp_path: Path) -> None:
    source = EVAL_ROOT / "benchmarks" / "rag" / "shopnova_599"
    package = tmp_path / "shopnova_599"
    package.mkdir()
    for path in source.iterdir():
        if path.is_file():
            package.joinpath(path.name).write_bytes(path.read_bytes())
    (package / "cases.json").write_text("{}\n", encoding="utf-8")
    with pytest.raises(PackageValidationError, match="hash"):
        assert_manifest_hashes(package)


def test_rag_102_remains_independent_of_599_drafts() -> None:
    rag_manifest = load_json(EVAL_ROOT / "benchmarks" / "rag" / "manifest.json")
    draft_manifest = load_json(
        EVAL_ROOT / "benchmarks" / "rag" / "shopnova_599" / "manifest.json"
    )
    assert rag_manifest["independent_of"] == "benchmarks/rag/shopnova_599"
    assert "benchmarks/rag" in str(draft_manifest["independent_of"])
    digest = hashlib.sha256(
        (EVAL_ROOT / "benchmarks" / "rag" / "cases.json").read_bytes()
    ).hexdigest()
    assert digest == rag_manifest["files"]["cases.json"]
