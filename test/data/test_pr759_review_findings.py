"""Regression tests for PR #759 review findings 1-4.

Passing these tests does not approve ground truth or mark a benchmark ready.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest
from shared.loaders.prediction import load_prediction_cases
from shared.validation.packages import (
    PackageValidationError,
    assert_dataset_hash_refs,
    assert_not_frozen_without_approval,
    assert_prediction_cases_have_no_labels,
    load_json,
    sha256_file,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
OPENAPI_SPECS = EVAL_ROOT / "datasets" / "openapi" / "v1" / "specs"
API_CONTRACT = EVAL_ROOT / "benchmarks" / "api_contract"

SPEC_733_HASHES = {
    "openai_0873050c19e6aa01ab8529c96108bfa97b86ecbb.yaml": (
        "11291470dc342ce585a4859fe0dccc70448f9f8872ea48b66a4c7d757ac27686"
    ),
    "openai_45a7d3cc4c6ea83ee8670c8335d4f89be35a9246.yaml": (
        "1c98d2b3c54c2f9c12f9e7d955c03461a257bef62ef8949adfa2140cef0dd31e"
    ),
    "openai_5b2ca2802bbe07c128d9ec1c4a6f9f5b3766201b.yaml": (
        "303a54ce70f3168728d8aa03e07257f007504649ee325076851a04c5fff9f4c9"
    ),
    "openai_84a02f9accbb47ea4a377d271406f0e571c64bcb.yaml": (
        "44f9636d0d85d6545b2e21594fa2222f18094855d64397bcd2152d55aab93c6d"
    ),
    "openai_a27cad2f601ad3a91d13931dd8679c3042bbae94.yaml": (
        "72880aa285b86580554af8c4e523be5678f1e3036575fd999dd99cb9f6b0f570"
    ),
    "openai_bcebb19ea6f419e0aa129b54b0ee1079017536e7.yaml": (
        "ea7b2ecc70628591ad27c818ae8d96f6d8a7ca97d263f4f805488b2c63bdd8fe"
    ),
    "openai_d79e72ebf4fc5aeb0c9e37cf9f883014d0e05c1a.yaml": (
        "539026a855ce9a14af5a9a673857f25b61e755aebb1bdf36352afaf563ceaf9b"
    ),
    "openai_d9c3021a243c502a902d71c88b60800151425bf7.yaml": (
        "de860dedf5991b88799b586bd1d3b52656c5e991c3a3939316b597d68a45686a"
    ),
    "openai_f66aba4f16fbb060068e042110a01cc8e041545f.yaml": (
        "af8f37509628d036514d79ed04becf9a4a712c35222fab32f387a1c43c52a487"
    ),
}

VALID_SPECS = {
    "openai_45a7d3cc4c6ea83ee8670c8335d4f89be35a9246.yaml",
    "openai_5b2ca2802bbe07c128d9ec1c4a6f9f5b3766201b.yaml",
}

INVALID_SPEC_ERRORS = {
    "openai_0873050c19e6aa01ab8529c96108bfa97b86ecbb.yaml": (
        "None is not valid under any of the given schemas"
    ),
    "openai_84a02f9accbb47ea4a377d271406f0e571c64bcb.yaml": (
        "None is not valid under any of the given schemas"
    ),
    "openai_a27cad2f601ad3a91d13931dd8679c3042bbae94.yaml": (
        "'inf' is not of type 'integer'"
    ),
    "openai_bcebb19ea6f419e0aa129b54b0ee1079017536e7.yaml": (
        "None is not valid under any of the given schemas"
    ),
    "openai_d79e72ebf4fc5aeb0c9e37cf9f883014d0e05c1a.yaml": (
        "None is not valid under any of the given schemas"
    ),
    "openai_d9c3021a243c502a902d71c88b60800151425bf7.yaml": (
        "'inf' is not of type 'integer'"
    ),
    "openai_f66aba4f16fbb060068e042110a01cc8e041545f.yaml": (
        "None is not valid under any of the given schemas"
    ),
}

NOT_APPLICABLE_SCENARIO_IDS = (
    "private_spec_a-remove-schema",
    "private_spec_a-change-property-type",
    "private_spec_a-restrict-enum",
    "private_spec_a-add-enum-value",
    "private_spec_a-remove-response-200",
    "private_spec_b-remove-query-param",
    "private_spec_b-remove-schema",
    "private_spec_b-restrict-enum",
    "private_spec_b-add-enum-value",
    "private_spec_b-remove-response-200",
)

RESULTS_733_SHA = "09f2b5fa0c313361f3a0f0e25d585839fd80698d8f666879ba6f15dc0e28b473"
DIAGNOSIS_733_SHA = "b59e18e84cd437b715de6d078381a79860e697696e7f1539100b847f372e7474"
SUMMARY_733_SHA = "2bd99d7f9d0849c0ac6ee1ec7600dd4ddd1dc7265f41229dedc7668e34c3ab2b"

SHOPNOVA_OBSERVED = "216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195"
SHOPNOVA_PREVIOUSLY_APPROVED = (
    "5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58"
)


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _approved_lifecycle_package(root: Path) -> Path:
    package = root / "approved_pkg"
    package.mkdir()
    lifecycle = {
        "approval_status": "frozen",
        "dual_reviewed": True,
        "frozen": True,
        "gt_freeze_id": "gt-freeze-approved-1",
        "reviewers": [
            {
                "reviewer_id": "reviewer-a",
                "decision": "approve",
                "recorded_at": "2026-12-01T00:00:00Z",
            },
            {
                "reviewer_id": "reviewer-b",
                "decision": "approve",
                "recorded_at": "2026-12-01T01:00:00Z",
            },
        ],
        "adjudication": {
            "required": False,
            "adjudicator": None,
            "adjudication_decision": None,
        },
        "owner_approval": {
            "approved": True,
            "approver_id": "owner-1",
            "recorded_at": "2026-12-02T00:00:00Z",
        },
        "evidence_integrity": {
            "dataset_sha256": SHOPNOVA_OBSERVED,
            "approved_corpus_sha256": SHOPNOVA_OBSERVED,
            "corpus_integrity_status": "approved",
        },
    }
    cases = {
        **lifecycle,
        "dataset_id": "kernector.datasets.shopnova.v1",
        "cases": [{"case_id": "C-1", "query": "example"}],
    }
    labels = {
        **lifecycle,
        "dataset_id": "kernector.datasets.shopnova.v1",
        "cases": [{"case_id": "C-1", "expected_source_ids": ["SRC-1"]}],
    }
    manifest = {
        **lifecycle,
        "dataset_id": "kernector.datasets.shopnova.v1",
        "files": {},
    }
    _write_json(package / "cases.json", cases)
    _write_json(package / "ground_truth.json", labels)
    _write_json(package / "manifest.json", manifest)
    (package / "rubric.json").write_text("{}\n", encoding="utf-8")
    (package / "review_worksheet.csv").write_text("case_id\n", encoding="utf-8")
    (package / "README.md").write_text("synthetic\n", encoding="utf-8")
    return package


class TestFinding1OpenApiValidation:
    def test_yaml_parse_is_not_openapi_compliance(self) -> None:
        from shared.validation.openapi_spec import (
            parse_openapi_yaml,
            validate_openapi_document,
        )

        invalid_path = OPENAPI_SPECS / next(iter(INVALID_SPEC_ERRORS))
        parsed = parse_openapi_yaml(invalid_path.read_bytes())
        assert parsed.yaml_parsed is True
        assert isinstance(parsed.document, dict)
        compliance = validate_openapi_document(parsed.document)
        assert compliance.openapi_valid is False
        assert compliance.error

    def test_validator_is_version_aware_openapi_not_yaml_safe_load(self) -> None:
        from shared.validation import openapi_spec

        source = inspect.getsource(openapi_spec)
        assert "openapi_spec_validator" in source
        assert "yaml.safe_load structure check" not in source
        valid_path = OPENAPI_SPECS / next(iter(VALID_SPECS))
        parsed = openapi_spec.parse_openapi_yaml(valid_path.read_bytes())
        assert parsed.openapi_version == "3.0.0"
        result = openapi_spec.validate_openapi_document(parsed.document)
        assert result.openapi_valid is True
        assert result.validator_name == "openapi_spec_validator"

    def test_nine_specs_reconcile_to_733_hashes_and_failures(self) -> None:
        from shared.validation.openapi_spec import validate_openapi_file

        valid = 0
        invalid = 0
        for name, expected_hash in SPEC_733_HASHES.items():
            path = OPENAPI_SPECS / name
            assert sha256_file(path) == expected_hash
            result = validate_openapi_file(path)
            assert result.sha256 == expected_hash
            if name in VALID_SPECS:
                assert result.yaml_parsed is True
                assert result.openapi_valid is True
                valid += 1
            else:
                assert result.yaml_parsed is True
                assert result.openapi_valid is False
                assert INVALID_SPEC_ERRORS[name] in (result.error or "")
                invalid += 1
        assert valid == 2
        assert invalid == 7

    def test_manifest_records_failures_and_pair_eligibility(self) -> None:
        manifest = load_json(API_CONTRACT / "manifest.json")
        rows = {row["path"]: row for row in manifest["independent_spec_validation"]}
        assert set(rows) == set(SPEC_733_HASHES)
        for name, row in rows.items():
            assert row["sha256"] == SPEC_733_HASHES[name]
            assert row["yaml_parsed"] is True
            assert "yaml.safe_load" not in str(row.get("validator", ""))
            assert row["validator"] == "openapi_spec_validator"
            if name in VALID_SPECS:
                assert row["openapi_valid"] is True
                assert row["independent_valid"] is True
            else:
                assert row["openapi_valid"] is False
                assert row["independent_valid"] is False
                assert INVALID_SPEC_ERRORS[name] in row["independent_error"]
                assert row["role"] == "validation_negative"
        eligibility = {
            item["pair_id"]: item for item in manifest["pair_eligibility"]
        }
        assert eligibility["openai-45a7d3cc-5b2ca280"]["breaking_change_scoring"] is True
        for pair_id in (
            "openai-a27cad2f-d9c3021a",
            "openai-0873050c-f66aba4f",
            "openai-d79e72eb-84a02f9a",
            "openai-84a02f9a-bcebb19e",
        ):
            assert eligibility[pair_id]["breaking_change_scoring"] is False
            assert eligibility[pair_id]["reason"]
        diagnosis = manifest["openapi_diagnosis_provenance"]
        assert diagnosis["source_sha256"] == DIAGNOSIS_733_SHA
        assert diagnosis["source_path"].endswith("public_openapi_diagnosis.json")

    def test_invalid_pairs_are_excluded_from_accuracy_scoring(self) -> None:
        from shared.scoring.api_contract import breaking_change_accuracy_denominator

        scored = breaking_change_accuracy_denominator(API_CONTRACT)
        assert "openai-45a7d3cc-5b2ca280" in scored
        assert "openai-a27cad2f-d9c3021a" not in scored
        assert "openai-0873050c-f66aba4f" not in scored
        assert "no-change-openai_a27cad2f601ad3a91d13931dd8679c3042bbae94" not in scored
        for scenario_id in NOT_APPLICABLE_SCENARIO_IDS:
            assert scenario_id not in scored

    def test_original_spec_bytes_are_unchanged(self) -> None:
        meta = load_json(EVAL_ROOT / "datasets" / "openapi" / "v1" / "dataset_meta.json")
        for name, expected in SPEC_733_HASHES.items():
            assert meta["spec_sha256"][name] == expected
            assert sha256_file(OPENAPI_SPECS / name) == expected


class TestFinding2Lifecycle:
    def test_current_packages_remain_unapproved_without_fabricated_freeze(self) -> None:
        meta = load_json(EVAL_ROOT / "datasets" / "shopnova" / "v1" / "dataset_meta.json")
        assert meta["integrity_status"] == "corpus_hash_drift_awaiting_reapproval"
        assert meta["corpus_sha256"] == SHOPNOVA_OBSERVED
        assert meta["approved_corpus_sha256"] == SHOPNOVA_PREVIOUSLY_APPROVED
        for relative in (
            "rag/shopnova_599",
            "test_design",
            "judge_calibration",
            "code_dependencies",
            "change_impact",
            "api_contract",
            "api_downstream_impact",
        ):
            manifest = load_json(EVAL_ROOT / "benchmarks" / relative / "manifest.json")
            assert manifest.get("approval_status") == "draft"
            assert manifest.get("gt_freeze_id") in (None, "")
            assert manifest.get("frozen") in (None, False)
            assert_not_frozen_without_approval(EVAL_ROOT / "benchmarks" / relative)

    def test_dataset_hash_check_does_not_require_permanent_drift(self) -> None:
        source = inspect.getsource(assert_dataset_hash_refs)
        assert "ShopNova drift gate was cleared without reapproval" not in source
        assert_dataset_hash_refs(EVAL_ROOT)

    def test_approved_lifecycle_allows_gt_freeze_id(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        assert_not_frozen_without_approval(package)

    def test_gt_freeze_id_rejected_on_draft(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            payload = load_json(package / name)
            payload["approval_status"] = "draft"
            payload["dual_reviewed"] = False
            payload["frozen"] = False
            _write_json(package / name, payload)
        with pytest.raises(PackageValidationError, match="gt_freeze_id"):
            assert_not_frozen_without_approval(package)

    def test_same_reviewer_twice_is_rejected(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            payload = load_json(package / name)
            payload["reviewers"][1]["reviewer_id"] = "reviewer-a"
            _write_json(package / name, payload)
        with pytest.raises(PackageValidationError, match="distinct"):
            assert_not_frozen_without_approval(package)

    def test_missing_recorded_decision_is_rejected(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            payload = load_json(package / name)
            payload["reviewers"][0]["decision"] = ""
            _write_json(package / name, payload)
        with pytest.raises(PackageValidationError, match="decision"):
            assert_not_frozen_without_approval(package)

    def test_disagreement_requires_adjudication(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            payload = load_json(package / name)
            payload["reviewers"][1]["decision"] = "reject"
            payload["adjudication"] = {
                "required": True,
                "adjudicator": None,
                "adjudication_decision": None,
            }
            _write_json(package / name, payload)
        with pytest.raises(PackageValidationError, match="adjudicat"):
            assert_not_frozen_without_approval(package)

    def test_freeze_blocked_without_owner_approval(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            payload = load_json(package / name)
            payload["owner_approval"] = {
                "approved": False,
                "approver_id": None,
                "recorded_at": None,
            }
            _write_json(package / name, payload)
        with pytest.raises(PackageValidationError, match="owner"):
            assert_not_frozen_without_approval(package)

    def test_freeze_blocked_while_corpus_hash_drift_open(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            payload = load_json(package / name)
            payload["evidence_integrity"] = {
                "dataset_sha256": SHOPNOVA_OBSERVED,
                "approved_corpus_sha256": SHOPNOVA_PREVIOUSLY_APPROVED,
                "corpus_integrity_status": "corpus_hash_drift_awaiting_reapproval",
            }
            _write_json(package / name, payload)
        with pytest.raises(PackageValidationError, match="drift|reapproval|approved"):
            assert_not_frozen_without_approval(package)

    def test_explicitly_approved_corpus_hash_is_supported(self, tmp_path: Path) -> None:
        from shared.validation.lifecycle import assert_corpus_hash_integrity

        meta = {
            "corpus_sha256": SHOPNOVA_OBSERVED,
            "approved_corpus_sha256": SHOPNOVA_OBSERVED,
            "integrity_status": "approved",
        }
        assert_corpus_hash_integrity(meta, observed_sha256=SHOPNOVA_OBSERVED)
        drifted = {
            "corpus_sha256": SHOPNOVA_OBSERVED,
            "approved_corpus_sha256": SHOPNOVA_PREVIOUSLY_APPROVED,
            "integrity_status": "corpus_hash_drift_awaiting_reapproval",
        }
        assert_corpus_hash_integrity(drifted, observed_sha256=SHOPNOVA_OBSERVED)
        with pytest.raises(PackageValidationError, match="approved"):
            assert_corpus_hash_integrity(
                {
                    "corpus_sha256": SHOPNOVA_OBSERVED,
                    "approved_corpus_sha256": SHOPNOVA_PREVIOUSLY_APPROVED,
                    "integrity_status": "approved",
                },
                observed_sha256=SHOPNOVA_OBSERVED,
            )


class TestFinding3Applicability:
    def test_scenario_level_records_recovered_from_733(self) -> None:
        ledger = load_json(API_CONTRACT / "applicability.json")
        assert ledger["source_sha256"] == RESULTS_733_SHA
        assert ledger["public_summary_sha256"] == SUMMARY_733_SHA
        records = ledger["scenarios"]
        assert len(records) == 38
        statuses = [row["status"] for row in records]
        assert statuses.count("EXECUTED") == 28
        assert statuses.count("NOT_APPLICABLE") == 10
        assert statuses.count("BLOCKED") == 0
        na_ids = [row["scenario_id"] for row in records if row["status"] == "NOT_APPLICABLE"]
        assert tuple(na_ids) == NOT_APPLICABLE_SCENARIO_IDS or set(na_ids) == set(
            NOT_APPLICABLE_SCENARIO_IDS
        )
        for row in records:
            assert row["scenario_id"]
            assert row["status"] in {"EXECUTED", "NOT_APPLICABLE", "BLOCKED"}
            if row["status"] == "NOT_APPLICABLE":
                assert row["reason"] == "mutation_not_applicable_to_this_specification"
                assert row["applied"] is False
        assert ledger["counts"] == {
            "candidate": 38,
            "applicable": 28,
            "blocked": 0,
            "executed": 28,
            "not_applicable": 10,
        }

    def test_historical_execution_is_preserved_separately(self) -> None:
        applicability = load_json(API_CONTRACT / "applicability.json")
        execution = load_json(API_CONTRACT / "historical_execution.json")
        assert "classification_matches_expected" not in json.dumps(applicability)
        executed = [
            row for row in execution["scenarios"] if row["status"] == "EXECUTED"
        ]
        assert len(executed) == 28
        assert execution["source_sha256"] == RESULTS_733_SHA
        assert execution["matched_expected"] == 24
        assert all("predicted_breaking" in row or "classification" in row for row in executed)

    def test_manifest_and_rubric_distinguish_applicability(self) -> None:
        manifest = load_json(API_CONTRACT / "manifest.json")
        rubric = load_json(API_CONTRACT / "rubric.json")
        coverage = manifest["applicability"]
        assert coverage["candidate"] == 38
        assert coverage["not_applicable"] == 10
        assert coverage["executed"] == 28
        assert set(coverage["not_applicable_scenario_ids"]) == set(
            NOT_APPLICABLE_SCENARIO_IDS
        )
        scoring = rubric["scoring"]
        assert scoring["exclude_not_applicable_from_accuracy"] is True
        assert scoring["exclude_invalid_openapi_pairs_from_accuracy"] is True
        assert "NOT_APPLICABLE" in json.dumps(rubric)

    def test_readiness_docs_record_applicability_and_invalid_specs(self) -> None:
        human = (EVAL_ROOT / "HUMAN_REVIEW.md").read_text(encoding="utf-8")
        inventory = (EVAL_ROOT / "INVENTORY.md").read_text(encoding="utf-8")
        readme = (API_CONTRACT / "README.md").read_text(encoding="utf-8")
        for text in (human, inventory, readme):
            assert "NOT_APPLICABLE" in text
            assert "7" in text
        assert "openapi_spec_validator" in readme or "OpenAPI" in readme


class TestFinding4Leakage:
    def test_nested_gold_labels_fail_closed(self, tmp_path: Path) -> None:
        source = EVAL_ROOT / "benchmarks" / "test_design"
        package = tmp_path / "test_design"
        package.mkdir()
        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            package.joinpath(name).write_text(
                (source / name).read_text(encoding="utf-8"), encoding="utf-8"
            )
        cases = load_json(package / "cases.json")
        cases["cases"][0]["meta"] = {"expected_functions": ["secret"]}
        _write_json(package / "cases.json", cases)
        with pytest.raises(PackageValidationError, match="leaks|allow"):
            load_prediction_cases(package)
        with pytest.raises(PackageValidationError, match="leaks|allow"):
            assert_prediction_cases_have_no_labels(package)

    def test_nested_array_gold_labels_fail_closed(self, tmp_path: Path) -> None:
        source = EVAL_ROOT / "benchmarks" / "code_dependencies"
        package = tmp_path / "code_dependencies"
        package.mkdir()
        (package / "cases.json").write_text(
            (source / "cases.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
        cases = load_json(package / "cases.json")
        cases["cases"][0]["hints"] = [{"expected_classes": ["Leak"]}]
        _write_json(package / "cases.json", cases)
        with pytest.raises(PackageValidationError, match="leaks|allow"):
            load_prediction_cases(package)

    def test_workload_allowlists_cover_current_packages(self) -> None:
        from shared.validation.prediction_schema import WORKLOAD_ALLOWED_FIELDS

        assert "reference_context" in WORKLOAD_ALLOWED_FIELDS["judge_calibration"]
        assert "candidate_output" in WORKLOAD_ALLOWED_FIELDS["judge_calibration"]
        assert "expected_functions" not in WORKLOAD_ALLOWED_FIELDS["code_dependencies"]
        assert "expected_classes" not in WORKLOAD_ALLOWED_FIELDS["code_dependencies"]
        assert "expected_breaking" not in WORKLOAD_ALLOWED_FIELDS["api_contract"]
        for relative in (
            "rag",
            "rag/shopnova_599",
            "test_design",
            "judge_calibration",
            "code_dependencies",
            "change_impact",
            "api_contract",
            "api_downstream_impact",
        ):
            cases = load_prediction_cases(EVAL_ROOT / "benchmarks" / relative)
            assert cases

    def test_judge_calibration_keeps_legitimate_inputs(self) -> None:
        cases = load_prediction_cases(EVAL_ROOT / "benchmarks" / "judge_calibration")
        first = next(item for item in cases if item.get("case_id") == "JC-001")
        assert first["reference_context"]
        assert first["candidate_output"]
        assert "expected_human_labels" not in first

    def test_mutation_identifiers_are_not_exposed_to_models(self) -> None:
        cases = load_prediction_cases(EVAL_ROOT / "benchmarks" / "api_contract")
        blob = json.dumps(cases)
        assert "remove-path" not in blob
        assert "restrict-enum" not in blob
        assert "private_spec_a-add-optional-path" not in blob
        for item in cases:
            assert "case_id" not in item
            assert item.get("prediction_id")
            assert "expected_breaking" not in item

    def test_downstream_mutation_identifiers_are_not_exposed_to_models(self) -> None:
        cases = load_prediction_cases(
            EVAL_ROOT / "benchmarks" / "api_downstream_impact"
        )
        blob = json.dumps(cases)
        assert "remove-path" not in blob
        assert "restrict-enum" not in blob
        assert "private_spec_a-add-optional-path" not in blob
        assert "down-private" not in blob
        for item in cases:
            assert "case_id" not in item
            assert "api_case_id" not in item
            assert item.get("prediction_id")
            assert "expected_breaking" not in item
            assert "downstream_impact" not in item

    def test_prediction_adapter_cannot_read_ground_truth(self) -> None:
        import shared.loaders.prediction as prediction

        source = inspect.getsource(prediction)
        assert "ground_truth" not in source
        assert "ground-truth" not in source

    def test_unknown_fields_fail_allowlist(self, tmp_path: Path) -> None:
        source = EVAL_ROOT / "benchmarks" / "rag" / "shopnova_599"
        package = tmp_path / "shopnova_599"
        package.mkdir()
        (package / "cases.json").write_text(
            (source / "cases.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
        cases = load_json(package / "cases.json")
        cases["cases"][0]["direct_dependencies"] = ["a.py"]
        _write_json(package / "cases.json", cases)
        with pytest.raises(PackageValidationError, match="allow|leaks"):
            load_prediction_cases(package)
