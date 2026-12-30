"""Regression tests for PR #759 review findings 1-4.

Passing these tests does not approve ground truth or mark a benchmark ready.
"""

from __future__ import annotations

import hashlib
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


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_approved_shopnova_dataset(eval_root: Path) -> str:
    dataset = eval_root / "datasets" / "shopnova" / "v1"
    dataset.mkdir(parents=True, exist_ok=True)
    corpus = b'{"tickets":[{"id":"SHN-SYN-1","title":"synthetic"}]}\n'
    (dataset / "corpus.json").write_bytes(corpus)
    digest = _sha256_bytes(corpus)
    _write_json(
        dataset / "dataset_meta.json",
        {
            "dataset_id": "kernector.datasets.shopnova.v1",
            "corpus_sha256": digest,
            "approved_corpus_sha256": digest,
            "integrity_status": "approved",
        },
    )
    return digest


def _bound_reviewers(
    *, dataset_sha256: str, ground_truth_sha256: str | None = None
) -> list[dict[str, str]]:
    reviewers = [
        {
            "reviewer_id": "reviewer-a",
            "decision": "approve",
            "recorded_at": "2026-12-01T00:00:00Z",
            "dataset_sha256": dataset_sha256,
        },
        {
            "reviewer_id": "reviewer-b",
            "decision": "approve",
            "recorded_at": "2026-12-01T01:00:00Z",
            "dataset_sha256": dataset_sha256,
        },
    ]
    if ground_truth_sha256:
        for reviewer in reviewers:
            reviewer["ground_truth_sha256"] = ground_truth_sha256
    return reviewers


def _cia_snapshot(index: int) -> dict[str, str]:
    return {
        "evidence_cutoff_at": "2026-12-01T00:00:00Z",
        "planning_revision_id": f"rev-synthetic-{index}",
        "content_hash": f"{index:064x}",
        "revision_at": "2026-11-30T00:00:00Z",
        "snapshot_origin": "historical_revision",
    }


def _set_first_cia_times(
    package: Path,
    *,
    case_cutoff: object,
    snapshot_cutoff: object,
    revision_at: object,
) -> None:
    cases = load_json(package / "cases.json")
    row = cases["cases"][0]
    row["evidence_cutoff_at"] = case_cutoff
    snapshot = row["planning_snapshot"]
    snapshot["evidence_cutoff_at"] = snapshot_cutoff
    snapshot["revision_at"] = revision_at
    _write_json(package / "cases.json", cases)
    _rebind_frozen_package_hashes(package)


def _write_cia_package(
    package: Path,
    payload: dict[str, object],
    *,
    extra_document_fields: dict[str, object] | None = None,
) -> None:
    package.mkdir()
    document: dict[str, object] = {
        "schema_version": "kernector.benchmarks.change_impact.v1",
        "cases": [payload],
    }
    if extra_document_fields:
        document.update(extra_document_fields)
    _write_json(package / "cases.json", document)


def _cia_prediction_payload(
    *,
    snapshot_origin: object | None = "historical_revision",
    include_origin: bool = True,
) -> dict[str, object]:
    snapshot: dict[str, object] = {
        "evidence_cutoff_at": "2026-12-01T00:00:00Z",
        "planning_revision_id": "rev-1",
        "content_hash": "d" * 64,
        "revision_at": "2026-11-30T00:00:00Z",
    }
    if include_origin:
        snapshot["snapshot_origin"] = snapshot_origin
    return {
        "case_id": "cia-1",
        "core_dimensions": ["work_items", "requirements", "tests", "conflicts"],
        "dataset_id": "kernector.datasets.shopnova.v1",
        "dataset_sha256": SHOPNOVA_OBSERVED,
        "dataset_version": "v1",
        "evidence_cutoff_at": "2026-12-01T00:00:00Z",
        "planning_snapshot": snapshot,
        "source_id": "SHN-187",
        "source_type": "user_story",
        "split": "tuning",
        "team_scope": "unknown",
    }


def _eligible_label(case_id: str) -> dict[str, object]:
    return {
        "case_id": case_id,
        "eligible": True,
        "eligible_core": True,
        "review_status": "dual_reviewed",
        "reviewer_a": "reviewer-a",
        "reviewer_b": "reviewer-b",
        "outcome_evidence_refs": [f"evidence://synthetic/{case_id}"],
        "expected_source_ids": ["SRC-1"],
    }


def _write_valid_frozen_package(
    root: Path,
    *,
    package_name: str = "approved_pkg",
    case_count: int = 1,
    change_impact: bool = False,
) -> Path:
    dataset_sha = _write_approved_shopnova_dataset(root)
    package = root / package_name
    package.mkdir()
    case_ids = [f"C-{index}" for index in range(1, case_count + 1)]
    cases_rows = []
    labels_rows = []
    for index, case_id in enumerate(case_ids, start=1):
        case_row: dict[str, object] = {"case_id": case_id, "query": "example"}
        if change_impact:
            case_row.update(
                {
                    "core_dimensions": [
                        "work_items",
                        "requirements",
                        "tests",
                        "conflicts",
                    ],
                    "evidence_cutoff_at": "2026-12-01T00:00:00Z",
                    "planning_snapshot": _cia_snapshot(index),
                    "source_id": f"SHN-SYN-{index}",
                    "source_type": "user_story",
                    "split": "tuning",
                    "team_scope": "unknown",
                    "dataset_id": "kernector.datasets.shopnova.v1",
                    "dataset_version": "v1",
                    "dataset_sha256": dataset_sha,
                }
            )
        cases_rows.append(case_row)
        labels_rows.append(_eligible_label(case_id))
    gt_lifecycle = {
        "approval_status": "frozen",
        "dual_reviewed": True,
        "frozen": True,
        "gt_freeze_id": "gt-freeze-approved-1",
        "eligible_core_count": case_count,
        "dataset_id": "kernector.datasets.shopnova.v1",
        "dataset_sha256": dataset_sha,
        "reviewers": _bound_reviewers(dataset_sha256=dataset_sha),
        "adjudication": {
            "required": False,
            "adjudicator": None,
            "adjudication_decision": None,
        },
        "owner_approval": {
            "approved": True,
            "approver_id": "owner-1",
            "recorded_at": "2026-12-02T00:00:00Z",
            "dataset_sha256": dataset_sha,
        },
        "evidence_integrity": {
            "dataset_sha256": dataset_sha,
            "approved_corpus_sha256": dataset_sha,
            "corpus_integrity_status": "approved",
        },
        "cases": labels_rows,
    }
    if change_impact:
        gt_lifecycle["required_eligible_core_floor"] = 30
    _write_json(package / "ground_truth.json", gt_lifecycle)
    ground_truth_sha256 = sha256_file(package / "ground_truth.json")
    bound_lifecycle = {
        **{
            key: value
            for key, value in gt_lifecycle.items()
            if key != "cases"
        },
        "reviewers": _bound_reviewers(
            dataset_sha256=dataset_sha, ground_truth_sha256=ground_truth_sha256
        ),
        "owner_approval": {
            "approved": True,
            "approver_id": "owner-1",
            "recorded_at": "2026-12-02T00:00:00Z",
            "dataset_sha256": dataset_sha,
            "ground_truth_sha256": ground_truth_sha256,
        },
        "evidence_integrity": {
            "dataset_sha256": dataset_sha,
            "approved_corpus_sha256": dataset_sha,
            "corpus_integrity_status": "approved",
            "ground_truth_sha256": ground_truth_sha256,
        },
    }
    cases = {**bound_lifecycle, "cases": cases_rows}
    _write_json(package / "cases.json", cases)
    cases_sha256 = sha256_file(package / "cases.json")
    manifest = {
        **bound_lifecycle,
        "files": {
            "cases.json": cases_sha256,
            "ground_truth.json": ground_truth_sha256,
        },
    }
    _write_json(package / "manifest.json", manifest)
    (package / "rubric.json").write_text("{}\n", encoding="utf-8")
    (package / "review_worksheet.csv").write_text("case_id\n", encoding="utf-8")
    (package / "README.md").write_text("synthetic\n", encoding="utf-8")
    return package


def _write_approved_openapi_dataset(eval_root: Path) -> str:
    dataset = eval_root / "datasets" / "openapi" / "v1"
    specs = dataset / "specs"
    specs.mkdir(parents=True, exist_ok=True)
    spec_bytes = b'openapi: 3.0.0\ninfo: {title: synthetic, version: "1"}\npaths: {}\n'
    (specs / "synthetic.yaml").write_bytes(spec_bytes)
    _write_json(dataset / "manifest.json", {"specs": ["synthetic.yaml"]})
    digest = sha256_file(dataset / "manifest.json")
    _write_json(
        dataset / "dataset_meta.json",
        {
            "dataset_id": "kernector.datasets.openapi.v1",
            "spec_sha256": {"synthetic.yaml": _sha256_bytes(spec_bytes)},
            "manifest_sha256": digest,
            "integrity_status": "approved",
            "approved_corpus_sha256": digest,
        },
    )
    return digest


def _write_valid_openapi_frozen_package(root: Path) -> Path:
    dataset_sha = _write_approved_openapi_dataset(root)
    package = _write_valid_frozen_package(root)

    def _to_openapi(_name: str, payload: dict) -> None:
        payload["dataset_id"] = "kernector.datasets.openapi.v1"
        payload["dataset_sha256"] = dataset_sha
        payload["evidence_integrity"]["dataset_sha256"] = dataset_sha
        payload["evidence_integrity"]["approved_corpus_sha256"] = dataset_sha
        for reviewer in payload["reviewers"]:
            reviewer["dataset_sha256"] = dataset_sha
        payload["owner_approval"]["dataset_sha256"] = dataset_sha

    _mutate_package_documents(package, _to_openapi)
    return package


def _approved_lifecycle_package(root: Path) -> Path:
    return _write_valid_frozen_package(root)


def _rebind_frozen_package_hashes(package: Path) -> None:
    ground_truth_sha256 = sha256_file(package / "ground_truth.json")
    cases = load_json(package / "cases.json")
    dataset_sha = str(cases.get("dataset_sha256") or "")
    for reviewer in cases.get("reviewers") or []:
        if isinstance(reviewer, dict) and "dataset_sha256" in reviewer:
            reviewer["ground_truth_sha256"] = ground_truth_sha256
    owner = cases.get("owner_approval")
    if isinstance(owner, dict) and "dataset_sha256" in owner:
        owner["ground_truth_sha256"] = ground_truth_sha256
    evidence = cases.get("evidence_integrity")
    if isinstance(evidence, dict) and "ground_truth_sha256" in evidence:
        evidence["ground_truth_sha256"] = ground_truth_sha256
    _write_json(package / "cases.json", cases)
    cases_sha256 = sha256_file(package / "cases.json")
    manifest = load_json(package / "manifest.json")
    manifest["reviewers"] = cases.get("reviewers")
    manifest["owner_approval"] = cases.get("owner_approval")
    manifest["evidence_integrity"] = cases.get("evidence_integrity")
    files = manifest.get("files")
    if not isinstance(files, dict):
        files = {}
        manifest["files"] = files
    files["cases.json"] = cases_sha256
    files["ground_truth.json"] = ground_truth_sha256
    if dataset_sha:
        manifest["dataset_sha256"] = dataset_sha
    _write_json(package / "manifest.json", manifest)


def _mutate_package_documents(
    package: Path, mutator, *, rebind_hashes: bool = True
) -> None:
    for name in ("cases.json", "ground_truth.json", "manifest.json"):
        payload = load_json(package / name)
        mutator(name, payload)
        _write_json(package / name, payload)
    if rebind_hashes:
        _rebind_frozen_package_hashes(package)


def _invalid_finding_freeze_package(root: Path) -> Path:
    package = root / "change_impact"
    package.mkdir()
    fake = "a" * 64
    lifecycle = {
        "approval_status": "frozen",
        "dual_reviewed": True,
        "frozen": True,
        "gt_freeze_id": "gt-freeze-invalid-1",
        "eligible_core_count": 0,
        "required_eligible_core_floor": 30,
        "reviewers": [
            {
                "reviewer_id": "reviewer-a",
                "decision": "reject",
                "recorded_at": "not-a-timestamp",
            },
            {
                "reviewer_id": "reviewer-b",
                "decision": "reject",
                "recorded_at": "also-invalid",
            },
        ],
        "owner_approval": {
            "approved": True,
            "approver_id": "owner-1",
            "recorded_at": "bad-owner-time",
        },
        "evidence_integrity": {
            "dataset_sha256": fake,
            "approved_corpus_sha256": fake,
            "corpus_integrity_status": "approved",
        },
    }
    cases = {
        **lifecycle,
        "dataset_id": "kernector.datasets.shopnova.v1",
        "cases": [
            {
                "case_id": "cia-1",
                "planning_snapshot": None,
                "evidence_cutoff_at": None,
            }
        ],
    }
    labels = {
        **lifecycle,
        "dataset_id": "kernector.datasets.shopnova.v1",
        "cases": [
            {
                "case_id": "cia-1",
                "eligible_core": False,
                "review_status": "blocked_missing_evidence",
                "outcome_evidence_refs": [],
            }
        ],
    }
    manifest = {
        **lifecycle,
        "dataset_id": "kernector.datasets.shopnova.v1",
        "files": {},
    }
    _write_json(package / "cases.json", cases)
    _write_json(package / "ground_truth.json", labels)
    _write_json(package / "manifest.json", manifest)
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

        def _draft(_name: str, payload: dict) -> None:
            payload["approval_status"] = "draft"
            payload["dual_reviewed"] = False
            payload["frozen"] = False

        _mutate_package_documents(package, _draft)
        with pytest.raises(PackageValidationError, match="gt_freeze_id"):
            assert_not_frozen_without_approval(package)

    def test_same_reviewer_twice_is_rejected(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _same(_name: str, payload: dict) -> None:
            payload["reviewers"][1]["reviewer_id"] = "reviewer-a"

        _mutate_package_documents(package, _same)
        with pytest.raises(PackageValidationError, match="distinct"):
            assert_not_frozen_without_approval(package)

    def test_missing_recorded_decision_is_rejected(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _missing(_name: str, payload: dict) -> None:
            payload["reviewers"][0]["decision"] = ""

        _mutate_package_documents(package, _missing)
        with pytest.raises(PackageValidationError, match="decision"):
            assert_not_frozen_without_approval(package)

    def test_disagreement_requires_adjudication(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _disagree(_name: str, payload: dict) -> None:
            payload["reviewers"][1]["decision"] = "reject"
            payload["adjudication"] = {
                "required": True,
                "adjudicator": None,
                "adjudication_decision": None,
            }

        _mutate_package_documents(package, _disagree)
        with pytest.raises(PackageValidationError, match="adjudicat"):
            assert_not_frozen_without_approval(package)

    def test_adjudication_without_timestamp_is_rejected(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _disagree(_name: str, payload: dict) -> None:
            payload["reviewers"][1]["decision"] = "reject"
            payload["adjudication"] = {
                "required": True,
                "adjudicator": "adjudicator-1",
                "adjudication_decision": "approve",
            }

        _mutate_package_documents(package, _disagree)
        with pytest.raises(PackageValidationError, match="adjudicat.*timestamp"):
            assert_not_frozen_without_approval(package)

    def test_frozen_approval_status_requires_frozen_flag(
        self, tmp_path: Path
    ) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _clear_flag(_name: str, payload: dict) -> None:
            payload["frozen"] = False

        _mutate_package_documents(package, _clear_flag)
        with pytest.raises(PackageValidationError, match="frozen"):
            assert_not_frozen_without_approval(package)

    def test_freeze_blocked_without_owner_approval(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _no_owner(_name: str, payload: dict) -> None:
            payload["owner_approval"] = {
                "approved": False,
                "approver_id": None,
                "recorded_at": None,
            }

        _mutate_package_documents(package, _no_owner)
        with pytest.raises(PackageValidationError, match="owner"):
            assert_not_frozen_without_approval(package)

    def test_freeze_blocked_while_corpus_hash_drift_open(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _drift(_name: str, payload: dict) -> None:
            payload["evidence_integrity"]["corpus_integrity_status"] = (
                "corpus_hash_drift_awaiting_reapproval"
            )
            payload["evidence_integrity"]["approved_corpus_sha256"] = (
                SHOPNOVA_PREVIOUSLY_APPROVED
            )

        _mutate_package_documents(package, _drift)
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

    def test_finding_invalid_freeze_package_is_rejected(self, tmp_path: Path) -> None:
        package = _invalid_finding_freeze_package(tmp_path)
        with pytest.raises(PackageValidationError):
            assert_not_frozen_without_approval(package)

    def test_matching_reject_decisions_do_not_qualify_freeze(
        self, tmp_path: Path
    ) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _reject(_name: str, payload: dict) -> None:
            payload["reviewers"][0]["decision"] = "reject"
            payload["reviewers"][1]["decision"] = "reject"

        _mutate_package_documents(package, _reject)
        with pytest.raises(PackageValidationError, match="reject|approv|decision"):
            assert_not_frozen_without_approval(package)

    def test_unknown_reviewer_decision_is_rejected(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _unknown(_name: str, payload: dict) -> None:
            payload["reviewers"][0]["decision"] = "maybe"

        _mutate_package_documents(package, _unknown)
        with pytest.raises(PackageValidationError, match="decision"):
            assert_not_frozen_without_approval(package)

    def test_invalid_reviewer_timestamps_are_rejected(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _bad_time(_name: str, payload: dict) -> None:
            payload["reviewers"][0]["recorded_at"] = "not-a-timestamp"

        _mutate_package_documents(package, _bad_time)
        with pytest.raises(PackageValidationError, match="timestamp"):
            assert_not_frozen_without_approval(package)

    def test_invalid_owner_timestamp_is_rejected(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _bad_owner(_name: str, payload: dict) -> None:
            payload["owner_approval"]["recorded_at"] = "bad-owner-time"

        _mutate_package_documents(package, _bad_owner)
        with pytest.raises(PackageValidationError, match="timestamp|owner"):
            assert_not_frozen_without_approval(package)

    def test_fabricated_matching_hashes_without_dataset_bytes_are_rejected(
        self, tmp_path: Path
    ) -> None:
        package = _approved_lifecycle_package(tmp_path)
        dataset = tmp_path / "datasets" / "shopnova" / "v1"
        (dataset / "corpus.json").unlink()
        fake = "a" * 64

        def _fake_hashes(_name: str, payload: dict) -> None:
            payload["dataset_sha256"] = fake
            payload["evidence_integrity"]["dataset_sha256"] = fake
            payload["evidence_integrity"]["approved_corpus_sha256"] = fake
            for reviewer in payload["reviewers"]:
                reviewer["dataset_sha256"] = fake
            payload["owner_approval"]["dataset_sha256"] = fake

        _mutate_package_documents(package, _fake_hashes, rebind_hashes=False)
        with pytest.raises(PackageValidationError, match="dataset|hash|corpus|bytes"):
            assert_not_frozen_without_approval(package)

    def test_dataset_hash_must_match_actual_bytes(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        corpus = tmp_path / "datasets" / "shopnova" / "v1" / "corpus.json"
        corpus.write_bytes(b'{"tickets":[{"id":"TAMPERED"}]}\n')
        with pytest.raises(PackageValidationError, match="dataset|hash|corpus|bytes"):
            assert_not_frozen_without_approval(package)

    def test_dataset_hash_must_match_trusted_metadata(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        meta_path = tmp_path / "datasets" / "shopnova" / "v1" / "dataset_meta.json"
        meta = load_json(meta_path)
        meta["corpus_sha256"] = "b" * 64
        _write_json(meta_path, meta)
        with pytest.raises(PackageValidationError, match="dataset|hash|corpus|meta"):
            assert_not_frozen_without_approval(package)

    def test_zero_eligible_core_cases_cannot_freeze(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _zero(_name: str, payload: dict) -> None:
            payload["eligible_core_count"] = 0
            if _name == "ground_truth.json":
                payload["cases"][0]["eligible"] = False
                payload["cases"][0]["eligible_core"] = False

        _mutate_package_documents(package, _zero)
        with pytest.raises(PackageValidationError, match="eligible"):
            assert_not_frozen_without_approval(package)

    def test_missing_outcome_evidence_blocks_freeze(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _no_evidence(name: str, payload: dict) -> None:
            if name == "ground_truth.json":
                payload["cases"][0]["outcome_evidence_refs"] = []

        _mutate_package_documents(package, _no_evidence)
        with pytest.raises(PackageValidationError, match="evidence"):
            assert_not_frozen_without_approval(package)

    def test_incomplete_case_reviews_block_freeze(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _incomplete(name: str, payload: dict) -> None:
            if name == "ground_truth.json":
                payload["cases"][0]["review_status"] = "draft"
                payload["cases"][0]["reviewer_a"] = ""
                payload["cases"][0]["reviewer_b"] = ""

        _mutate_package_documents(package, _incomplete)
        with pytest.raises(PackageValidationError, match="review"):
            assert_not_frozen_without_approval(package)

    def test_missing_planning_snapshot_blocks_change_impact_freeze(
        self, tmp_path: Path
    ) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="change_impact",
            case_count=30,
            change_impact=True,
        )

        def _drop_snapshot(name: str, payload: dict) -> None:
            if name == "cases.json":
                payload["cases"][0]["planning_snapshot"] = None
                payload["cases"][0]["evidence_cutoff_at"] = None

        _mutate_package_documents(package, _drop_snapshot)
        with pytest.raises(PackageValidationError, match="snapshot|cutoff|eligible"):
            assert_not_frozen_without_approval(package)

    def test_change_impact_freeze_requires_thirty_eligible_core_cases(
        self, tmp_path: Path
    ) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="change_impact",
            case_count=29,
            change_impact=True,
        )
        with pytest.raises(PackageValidationError, match="30|eligible|floor"):
            assert_not_frozen_without_approval(package)

    def test_change_impact_freeze_floor_applies_without_directory_or_floor_field(
        self, tmp_path: Path
    ) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="cia_renamed",
            case_count=1,
            change_impact=True,
        )

        def _drop_floor(_name: str, payload: dict[str, object]) -> None:
            payload.pop("required_eligible_core_floor", None)

        _mutate_package_documents(package, _drop_floor)
        with pytest.raises(PackageValidationError, match="30|eligible|floor"):
            assert_not_frozen_without_approval(package)

    def test_change_impact_freeze_counts_eligible_core_not_eligible_only(
        self, tmp_path: Path
    ) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="change_impact",
            case_count=30,
            change_impact=True,
        )
        labels = load_json(package / "ground_truth.json")
        for row in labels["cases"]:
            row["eligible"] = True
            row["eligible_core"] = False
        _write_json(package / "ground_truth.json", labels)
        _rebind_frozen_package_hashes(package)
        with pytest.raises(PackageValidationError, match="30|eligible|floor|core"):
            assert_not_frozen_without_approval(package)

    def test_change_impact_freeze_floor_applies_from_ground_truth_labels(
        self, tmp_path: Path
    ) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="cia_labels",
            case_count=1,
            change_impact=True,
        )
        cases = load_json(package / "cases.json")
        for row in cases["cases"]:
            row.pop("planning_snapshot", None)
            row.pop("core_dimensions", None)
            row.pop("evidence_cutoff_at", None)
        _write_json(package / "cases.json", cases)
        labels = load_json(package / "ground_truth.json")
        for row in labels["cases"]:
            row["expected_impacted_work_items"] = ["WI-1"]
        _write_json(package / "ground_truth.json", labels)

        for name in ("cases.json", "ground_truth.json", "manifest.json"):
            payload = load_json(package / name)
            payload.pop("required_eligible_core_floor", None)
            _write_json(package / name, payload)
        _rebind_frozen_package_hashes(package)
        with pytest.raises(
            PackageValidationError, match="30|eligible|floor|snapshot|cutoff"
        ):
            assert_not_frozen_without_approval(package)

    def test_non_change_impact_freeze_does_not_require_thirty_cases(
        self, tmp_path: Path
    ) -> None:
        package = _approved_lifecycle_package(tmp_path)
        assert_not_frozen_without_approval(package)

    def test_valid_change_impact_freeze_with_thirty_cases_is_accepted(
        self, tmp_path: Path
    ) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="change_impact",
            case_count=30,
            change_impact=True,
        )
        assert_not_frozen_without_approval(package)

    def test_revision_before_case_cutoff_is_accepted(self, tmp_path: Path) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="change_impact",
            case_count=30,
            change_impact=True,
        )
        _set_first_cia_times(
            package,
            case_cutoff="2026-12-01T00:00:00Z",
            snapshot_cutoff="2026-12-01T00:00:00Z",
            revision_at="2026-11-30T00:00:00Z",
        )
        assert_not_frozen_without_approval(package)

    def test_revision_equal_to_case_cutoff_is_accepted(self, tmp_path: Path) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="change_impact",
            case_count=30,
            change_impact=True,
        )
        _set_first_cia_times(
            package,
            case_cutoff="2026-12-01T00:00:00Z",
            snapshot_cutoff="2026-12-01T00:00:00Z",
            revision_at="2026-12-01T00:00:00Z",
        )
        assert_not_frozen_without_approval(package)

    def test_revision_after_case_cutoff_is_rejected(self, tmp_path: Path) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="change_impact",
            case_count=30,
            change_impact=True,
        )
        _set_first_cia_times(
            package,
            case_cutoff="2026-12-01T00:00:00Z",
            snapshot_cutoff="2026-12-01T00:00:00Z",
            revision_at="2026-12-15T00:00:00Z",
        )
        with pytest.raises(PackageValidationError, match="cutoff|revision|after"):
            assert_not_frozen_without_approval(package)

    def test_contradictory_case_and_snapshot_cutoffs_are_rejected(
        self, tmp_path: Path
    ) -> None:
        package = _write_valid_frozen_package(
            tmp_path,
            package_name="change_impact",
            case_count=30,
            change_impact=True,
        )
        _set_first_cia_times(
            package,
            case_cutoff="2026-12-01T00:00:00Z",
            snapshot_cutoff="2026-12-02T00:00:00Z",
            revision_at="2026-11-30T00:00:00Z",
        )
        with pytest.raises(PackageValidationError, match="cutoff|contradict|consistent"):
            assert_not_frozen_without_approval(package)

    def test_missing_or_invalid_cutoff_timestamps_are_rejected(
        self, tmp_path: Path
    ) -> None:
        for index, (case_cutoff, snapshot_cutoff, revision_at) in enumerate(
            (
                (None, "2026-12-01T00:00:00Z", "2026-11-30T00:00:00Z"),
                ("2026-12-01T00:00:00Z", None, "2026-11-30T00:00:00Z"),
                ("not-a-timestamp", "2026-12-01T00:00:00Z", "2026-11-30T00:00:00Z"),
                ("2026-12-01T00:00:00", "2026-12-01T00:00:00Z", "2026-11-30T00:00:00Z"),
                ("2026-12-01T00:00:00Z", "2026-12-01T00:00:00Z", "2026-11-30T00:00:00"),
            )
        ):
            mutated = _write_valid_frozen_package(
                tmp_path / f"invalid-{index}",
                package_name="change_impact",
                case_count=30,
                change_impact=True,
            )
            _set_first_cia_times(
                mutated,
                case_cutoff=case_cutoff,
                snapshot_cutoff=snapshot_cutoff,
                revision_at=revision_at,
            )
            with pytest.raises(
                PackageValidationError, match="cutoff|timestamp|timezone|missing"
            ):
                assert_not_frozen_without_approval(mutated)

    def test_freeze_rejects_missing_or_current_content_snapshot_origin(
        self, tmp_path: Path
    ) -> None:
        for index, origin in enumerate((None, "current_content")):
            package = _write_valid_frozen_package(
                tmp_path / f"origin-{index}",
                package_name="change_impact",
                case_count=30,
                change_impact=True,
            )
            cases = load_json(package / "cases.json")
            snapshot = cases["cases"][0]["planning_snapshot"]
            if origin is None:
                snapshot.pop("snapshot_origin", None)
            else:
                snapshot["snapshot_origin"] = origin
            _write_json(package / "cases.json", cases)
            _rebind_frozen_package_hashes(package)
            with pytest.raises(
                PackageValidationError, match="origin|historical_revision"
            ):
                assert_not_frozen_without_approval(package)

    def test_cross_file_approval_status_must_match(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        manifest = load_json(package / "manifest.json")
        manifest["approval_status"] = "approved"
        _write_json(package / "manifest.json", manifest)
        _rebind_frozen_package_hashes(package)
        with pytest.raises(PackageValidationError, match="approval|status|consistent"):
            assert_not_frozen_without_approval(package)

    def test_cross_file_dataset_hash_must_match(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        labels = load_json(package / "ground_truth.json")
        labels["dataset_sha256"] = "c" * 64
        _write_json(package / "ground_truth.json", labels)
        _rebind_frozen_package_hashes(package)
        with pytest.raises(PackageValidationError, match="hash|dataset|consistent"):
            assert_not_frozen_without_approval(package)

    def test_cross_file_freeze_id_must_match(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        manifest = load_json(package / "manifest.json")
        manifest["gt_freeze_id"] = "gt-freeze-other"
        _write_json(package / "manifest.json", manifest)
        _rebind_frozen_package_hashes(package)
        with pytest.raises(PackageValidationError, match="freeze|consistent"):
            assert_not_frozen_without_approval(package)

    def test_reviewed_case_identities_must_match(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        labels = load_json(package / "ground_truth.json")
        labels["cases"][0]["case_id"] = "C-OTHER"
        _write_json(package / "ground_truth.json", labels)
        _rebind_frozen_package_hashes(package)
        with pytest.raises(PackageValidationError, match="case|identit|consistent"):
            assert_not_frozen_without_approval(package)

    def test_approval_records_must_bind_dataset_and_ground_truth_hashes(
        self, tmp_path: Path
    ) -> None:
        package = _approved_lifecycle_package(tmp_path)

        def _unbind(_name: str, payload: dict) -> None:
            for reviewer in payload["reviewers"]:
                reviewer.pop("dataset_sha256", None)
                reviewer.pop("ground_truth_sha256", None)
            payload["owner_approval"].pop("dataset_sha256", None)
            payload["owner_approval"].pop("ground_truth_sha256", None)

        _mutate_package_documents(package, _unbind, rebind_hashes=False)
        with pytest.raises(PackageValidationError, match="bind|hash"):
            assert_not_frozen_without_approval(package)

    def test_ground_truth_hash_must_match_file_bytes(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        labels = load_json(package / "ground_truth.json")
        labels["cases"][0]["expected_source_ids"] = ["SRC-TAMPERED"]
        _write_json(package / "ground_truth.json", labels)
        with pytest.raises(PackageValidationError, match="hash|ground"):
            assert_not_frozen_without_approval(package)

    def test_freeze_requires_trusted_dataset_id(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        meta_path = tmp_path / "datasets" / "shopnova" / "v1" / "dataset_meta.json"
        meta = load_json(meta_path)
        meta.pop("dataset_id")
        _write_json(meta_path, meta)
        with pytest.raises(PackageValidationError, match="dataset_id|metadata"):
            assert_not_frozen_without_approval(package)

    def test_freeze_rejects_path_like_dataset_id(self, tmp_path: Path) -> None:
        package = _approved_lifecycle_package(tmp_path)
        escaped = tmp_path / "datasets" / "shopnova/v1" / "v1"
        escaped.mkdir(parents=True)
        shop = tmp_path / "datasets" / "shopnova" / "v1"
        digest = sha256_file(shop / "corpus.json")
        (escaped / "corpus.json").write_bytes((shop / "corpus.json").read_bytes())
        _write_json(
            escaped / "dataset_meta.json",
            {
                "corpus_sha256": digest,
                "approved_corpus_sha256": digest,
                "integrity_status": "approved",
            },
        )

        def _path_id(_name: str, payload: dict) -> None:
            payload["dataset_id"] = "kernector.datasets.shopnova/v1.v1"

        _mutate_package_documents(package, _path_id)
        with pytest.raises(PackageValidationError, match="dataset_id|resolve|path"):
            assert_not_frozen_without_approval(package)

    def test_openapi_freeze_requires_approved_dataset_integrity(
        self, tmp_path: Path
    ) -> None:
        package = _write_valid_openapi_frozen_package(tmp_path)
        meta_path = tmp_path / "datasets" / "openapi" / "v1" / "dataset_meta.json"
        meta = load_json(meta_path)
        meta.pop("integrity_status")
        _write_json(meta_path, meta)
        with pytest.raises(PackageValidationError, match="integrity|approved"):
            assert_not_frozen_without_approval(package)

    def test_valid_openapi_freeze_is_accepted(self, tmp_path: Path) -> None:
        package = _write_valid_openapi_frozen_package(tmp_path)
        assert_not_frozen_without_approval(package)

    def test_openapi_freeze_rejects_spec_path_traversal(self, tmp_path: Path) -> None:
        package = _write_valid_openapi_frozen_package(tmp_path)
        dataset = tmp_path / "datasets" / "openapi" / "v1"
        secret = dataset / "secret.yaml"
        secret.write_bytes(b"secret-bytes\n")
        meta_path = dataset / "dataset_meta.json"
        meta = load_json(meta_path)
        meta["spec_sha256"] = {"../secret.yaml": _sha256_bytes(b"secret-bytes\n")}
        _write_json(meta_path, meta)
        with pytest.raises(PackageValidationError, match="spec|path|dataset|bytes"):
            assert_not_frozen_without_approval(package)

    def test_openapi_freeze_requires_spec_hashes(self, tmp_path: Path) -> None:
        package = _write_valid_openapi_frozen_package(tmp_path)
        meta_path = tmp_path / "datasets" / "openapi" / "v1" / "dataset_meta.json"
        meta = load_json(meta_path)
        meta["spec_sha256"] = {}
        _write_json(meta_path, meta)
        with pytest.raises(PackageValidationError, match="spec|hash|dataset"):
            assert_not_frozen_without_approval(package)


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

    def test_nested_planning_snapshot_gold_from_finding_is_rejected(
        self, tmp_path: Path
    ) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        payload = {
            "case_id": "x",
            "planning_snapshot": {
                "expected_impacted_tests": ["test-X"],
                "ground_truth": {"expected_impacts": ["Y"]},
            },
        }
        with pytest.raises(PackageValidationError, match="leaks|allow|nested|unknown"):
            assert_prediction_record_safe(
                payload, workload="change_impact", package_name="change_impact"
            )
        source = EVAL_ROOT / "benchmarks" / "change_impact"
        package = tmp_path / "change_impact"
        package.mkdir()
        (package / "cases.json").write_text(
            (source / "cases.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
        cases = load_json(package / "cases.json")
        cases["cases"][0]["planning_snapshot"] = payload["planning_snapshot"]
        _write_json(package / "cases.json", cases)
        with pytest.raises(PackageValidationError, match="leaks|allow|nested|unknown"):
            load_prediction_cases(package)

    def test_nested_unknown_planning_snapshot_fields_are_rejected(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        payload = {
            "case_id": "x",
            "planning_snapshot": {
                "evidence_cutoff_at": "2026-12-01T00:00:00Z",
                "planning_revision_id": "rev-1",
                "content_hash": "d" * 64,
                "revision_at": "2026-11-30T00:00:00Z",
                "notes": "not a snapshot field",
            },
        }
        with pytest.raises(PackageValidationError, match="allow|nested|unknown"):
            assert_prediction_record_safe(
                payload, workload="change_impact", package_name="change_impact"
            )

    def test_nested_array_unrecognized_gold_fields_are_rejected(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        payload = {
            "case_id": "cia-1",
            "core_dimensions": [
                "work_items",
                {"expected_dependencies": ["dep-1"], "expected_impacts": ["Y"]},
            ],
        }
        with pytest.raises(PackageValidationError, match="leaks|allow|nested"):
            assert_prediction_record_safe(
                payload, workload="change_impact", package_name="change_impact"
            )

    def test_expected_prefixed_keys_rejected_at_every_nesting(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        payload = {
            "case_id": "x",
            "planning_snapshot": {
                "evidence_cutoff_at": "2026-12-01T00:00:00Z",
                "planning_revision_id": "rev-1",
                "content_hash": "d" * 64,
                "revision_at": "2026-11-30T00:00:00Z",
                "nested": {"expected_answer_mode": "secret"},
            },
        }
        with pytest.raises(PackageValidationError, match="leaks|allow|nested"):
            assert_prediction_record_safe(
                payload, workload="change_impact", package_name="change_impact"
            )

    def test_valid_planning_snapshot_is_accepted(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        assert_prediction_record_safe(
            _cia_prediction_payload(),
            workload="change_impact",
            package_name="change_impact",
        )

    def test_snapshot_origin_allowlist_matches_733_policy(self) -> None:
        from shared.validation.prediction_schema import ALLOWED_SNAPSHOT_ORIGINS

        assert ALLOWED_SNAPSHOT_ORIGINS == frozenset(
            {"historical_revision", "current_content"}
        )

    def test_valid_historical_snapshot_is_accepted(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        assert_prediction_record_safe(
            _cia_prediction_payload(snapshot_origin="historical_revision"),
            workload="change_impact",
            package_name="change_impact",
        )

    def test_current_content_snapshot_in_exploratory_mode_is_accepted(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        assert_prediction_record_safe(
            _cia_prediction_payload(snapshot_origin="current_content"),
            workload="change_impact",
            package_name="change_impact",
            evaluation_mode="exploratory",
        )

    def test_current_content_snapshot_in_acceptance_mode_is_rejected(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        with pytest.raises(PackageValidationError, match="origin|historical|acceptance"):
            assert_prediction_record_safe(
                _cia_prediction_payload(snapshot_origin="current_content"),
                workload="change_impact",
                package_name="change_impact",
                evaluation_mode="acceptance",
            )

    def test_unknown_snapshot_origin_is_rejected(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        with pytest.raises(PackageValidationError, match="snapshot_origin"):
            assert_prediction_record_safe(
                _cia_prediction_payload(snapshot_origin="fabricated"),
                workload="change_impact",
                package_name="change_impact",
            )

    def test_missing_snapshot_origin_is_rejected_for_acceptance(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        with pytest.raises(PackageValidationError, match="snapshot_origin"):
            assert_prediction_record_safe(
                _cia_prediction_payload(include_origin=False),
                workload="change_impact",
                package_name="change_impact",
            )

    def test_nested_gold_labels_in_historical_snapshot_are_rejected(self) -> None:
        from shared.validation.prediction_schema import assert_prediction_record_safe

        payload = _cia_prediction_payload(snapshot_origin="historical_revision")
        snapshot = payload["planning_snapshot"]
        assert isinstance(snapshot, dict)
        snapshot["ground_truth"] = {"expected_impacts": ["Y"]}
        with pytest.raises(PackageValidationError, match="leaks|allow|nested|unknown"):
            assert_prediction_record_safe(
                payload, workload="change_impact", package_name="change_impact"
            )

    def test_null_planning_snapshot_remains_valid(self) -> None:
        cases = load_prediction_cases(EVAL_ROOT / "benchmarks" / "change_impact")
        assert cases
        assert cases[0]["planning_snapshot"] is None

    @pytest.mark.parametrize(
        ("snapshot_origin", "evaluation_mode"),
        (
            ("historical_revision", "acceptance"),
            ("historical_revision", "exploratory"),
            ("current_content", "exploratory"),
        ),
    )
    def test_loader_accepts_snapshot_for_evaluation_mode(
        self,
        tmp_path: Path,
        snapshot_origin: str,
        evaluation_mode: str,
    ) -> None:
        package = tmp_path / "change_impact"
        _write_cia_package(
            package, _cia_prediction_payload(snapshot_origin=snapshot_origin)
        )
        cases = load_prediction_cases(package, evaluation_mode=evaluation_mode)
        assert cases
        snapshot = cases[0]["planning_snapshot"]
        assert isinstance(snapshot, dict)
        assert snapshot["snapshot_origin"] == snapshot_origin

    def test_loader_rejects_current_content_in_acceptance_mode(
        self, tmp_path: Path
    ) -> None:
        package = tmp_path / "change_impact"
        _write_cia_package(
            package, _cia_prediction_payload(snapshot_origin="current_content")
        )
        with pytest.raises(PackageValidationError, match="origin|historical|acceptance"):
            load_prediction_cases(package, evaluation_mode="acceptance")

    def test_loader_default_mode_rejects_current_content(self, tmp_path: Path) -> None:
        package = tmp_path / "change_impact"
        _write_cia_package(
            package, _cia_prediction_payload(snapshot_origin="current_content")
        )
        with pytest.raises(PackageValidationError, match="origin|historical|acceptance"):
            load_prediction_cases(package)

    def test_loader_rejects_invalid_evaluation_mode(self, tmp_path: Path) -> None:
        package = tmp_path / "change_impact"
        _write_cia_package(
            package, _cia_prediction_payload(snapshot_origin="historical_revision")
        )
        with pytest.raises(PackageValidationError, match="evaluation_mode"):
            load_prediction_cases(package, evaluation_mode="draft")

    @pytest.mark.parametrize("evaluation_mode", ("acceptance", "exploratory"))
    def test_loader_rejects_nested_gold_labels_in_either_mode(
        self, tmp_path: Path, evaluation_mode: str
    ) -> None:
        package = tmp_path / "change_impact"
        payload = _cia_prediction_payload(snapshot_origin="historical_revision")
        snapshot = payload["planning_snapshot"]
        assert isinstance(snapshot, dict)
        snapshot["ground_truth"] = {"expected_impacts": ["Y"]}
        _write_cia_package(package, payload)
        with pytest.raises(PackageValidationError, match="leaks|allow|nested|unknown"):
            load_prediction_cases(package, evaluation_mode=evaluation_mode)

    def test_loader_evaluation_mode_is_keyword_only(self) -> None:
        signature = inspect.signature(load_prediction_cases)
        parameter = signature.parameters["evaluation_mode"]
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
        assert parameter.default == "acceptance"

    def test_loader_ignores_dataset_metadata_evaluation_mode(
        self, tmp_path: Path
    ) -> None:
        package = tmp_path / "change_impact"
        _write_cia_package(
            package,
            _cia_prediction_payload(snapshot_origin="current_content"),
            extra_document_fields={"evaluation_mode": "exploratory"},
        )
        with pytest.raises(PackageValidationError, match="origin|historical|acceptance"):
            load_prediction_cases(package)
        with pytest.raises(PackageValidationError, match="origin|historical|acceptance"):
            load_prediction_cases(package, evaluation_mode="acceptance")

    def test_package_validation_defaults_to_acceptance_origin_policy(
        self, tmp_path: Path
    ) -> None:
        package = tmp_path / "change_impact"
        _write_cia_package(
            package, _cia_prediction_payload(snapshot_origin="current_content")
        )
        with pytest.raises(PackageValidationError, match="origin|historical|acceptance"):
            assert_prediction_cases_have_no_labels(package)

    def test_package_validation_forwards_exploratory_evaluation_mode(
        self, tmp_path: Path
    ) -> None:
        package = tmp_path / "change_impact"
        _write_cia_package(
            package, _cia_prediction_payload(snapshot_origin="current_content")
        )
        assert_prediction_cases_have_no_labels(
            package, evaluation_mode="exploratory"
        )

    def test_prediction_loader_does_not_open_ground_truth(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = EVAL_ROOT / "benchmarks" / "code_dependencies"
        package = tmp_path / "code_dependencies"
        package.mkdir()
        (package / "cases.json").write_text(
            (source / "cases.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (package / "ground_truth.json").write_text(
            (source / "ground_truth.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        opened: list[str] = []
        original = Path.read_text

        def _tracking_read_text(self: Path, *args, **kwargs):
            opened.append(self.name)
            return original(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", _tracking_read_text)
        cases = load_prediction_cases(package)
        assert cases
        assert "cases.json" in opened
        assert "ground_truth.json" not in opened
        blob = json.dumps(cases)
        assert "expected_impacted_source_files" not in blob
        assert "expected_files" not in blob
