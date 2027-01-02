"""t169u prospective Graphify and controlled oasdiff contracts for #733."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename
from shared.loaders.prediction import load_prediction_cases
from shared.validation.packages import (
    DRAFT_PACKAGE_DIRS,
    case_records,
    load_json,
    validate_package,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"

HISTORICAL_CODE_CASES_SHA256 = (
    "dfc691066dfe19af90804da45c4946e6953df14a196630b2f7dcc14cb2e225e4"
)
HISTORICAL_CODE_GT_SHA256 = (
    "11e32c9007393ddcb7d01994fa7744cf1f224568ed8b305e39f2b85a1e4b3368"
)
OPENAPI_V1_MANIFEST_SHA256 = (
    "64a7bf1fa18cff1d2379dac10e10e94e70d7634d7aa477562fbf23df4e5c893d"
)
CHANGE_IMPACT_V1_CASES_SHA256 = (
    "9ad031c0ecae7abcea4aab64dcd41888a9e23164b08cbc203415cd604e2591e3"
)
CHANGE_IMPACT_V2_CASES_SHA256 = (
    "80d7b401913f1e2831a8681bce94922ae9a5cc5698403528b9e3b26da2a7124f"
)
OPENAPI_8FC7_SHA256 = (
    "76b4a3abea0243dc93aecdcb501415d4464b2ef9a55e09748a2b32cc7bc4f8fd"
)
SHOPNOVA_SNAPSHOT_TREE = (
    "b3789fbbe27f31fe4704a92b94c193bf6cab056173dcd957e9200035b5291d0b"
)
ERPNEXT_SNAPSHOT_TREE = (
    "78f557de19a8050400b8f671e32e3a1d9265b7605fa2e9d33e56bf91afb6c696"
)
FRAPPE_PIN_TREE = (
    "bdfb5f711e2a309c039d7e1b69a8dcb4be5bbec4f3f19e59840c029750cc2d2c"
)

PROSPECTIVE_IDS = tuple(f"PROS-{index:03d}" for index in range(1, 31))
TUNING_IDS = PROSPECTIVE_IDS[:15]
HELD_OUT_IDS = PROSPECTIVE_IDS[15:]
CONTROLLED_BREAKING = (
    "ctrl-openai-8fc7-remove-models",
    "ctrl-openai-8fc7-required-models-query",
    "ctrl-openai-8fc7-remove-engines",
)
CONTROLLED_NON_BREAKING = (
    "ctrl-openai-8fc7-remove-completion-model-required",
    "ctrl-openai-8fc7-optional-models-query",
    "ctrl-openai-8fc7-description-only",
    "ctrl-openai-8fc7-optional-list-models-property",
    "ctrl-openai-8fc7-add-path",
)
EMPTY_REQUIRED_IMPACT_IDS = {
    "PROS-004",
    "PROS-015",
    "PROS-017",
    "PROS-024",
    "PROS-028",
    "PROS-030",
}
HISTORICAL_PAIR_IDS = (
    "openai-8fc7f83b-45a7d3cc",
    "openai-a9b863bd-8fc7f83b",
)


def _sha256(path: Path) -> str:
    """Return the SHA-256 hex digest of a file.

    Args:
        path (Path): File to hash.

    Returns:
        str: Lowercase hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _snapshot_hashes() -> dict[str, dict[str, str]]:
    """Load committed snapshot and pin file hashes.

    Returns:
        dict[str, dict[str, str]]: Hashes keyed by dataset then relative path.
    """
    shopnova = load_json(
        EVAL_ROOT / "datasets" / "shopnova" / "source_snapshots" / "v1" / "manifest.json"
    )
    erpnext = load_json(
        EVAL_ROOT / "datasets" / "erpnext" / "source_snapshots" / "v1" / "manifest.json"
    )
    frappe = load_json(
        EVAL_ROOT / "datasets" / "frappe" / "source_pins" / "v1" / "verification.json"
    )
    return {
        "shopnova": {item["path"]: item["sha256"] for item in shopnova["files"]},
        "erpnext": {item["path"]: item["sha256"] for item in erpnext["files"]},
        "frappe": dict(frappe["file_hashes"]),
    }


def test_historical_packages_and_results_stay_byte_identical() -> None:
    """Historical Graphify, OpenAPI, and change-impact bytes stay pinned."""
    code = EVAL_ROOT / "benchmarks" / "code_dependencies"
    assert _sha256(code / "cases.json") == HISTORICAL_CODE_CASES_SHA256
    assert _sha256(code / "ground_truth.json") == HISTORICAL_CODE_GT_SHA256
    assert (
        _sha256(EVAL_ROOT / "datasets" / "openapi" / "v1" / "manifest.json")
        == OPENAPI_V1_MANIFEST_SHA256
    )
    assert (
        _sha256(EVAL_ROOT / "benchmarks" / "change_impact" / "cases.json")
        == CHANGE_IMPACT_V1_CASES_SHA256
    )
    assert (
        _sha256(EVAL_ROOT / "benchmarks" / "change_impact" / "v2" / "cases.json")
        == CHANGE_IMPACT_V2_CASES_SHA256
    )
    historical = load_json(code / "cases.json")
    assert len(historical["cases"]) == 30
    assert all(item["case_id"].startswith("SHN-") for item in historical["cases"])


def test_prospective_graphify_package_is_draft_and_not_historical() -> None:
    """Thirty prospective scenarios stay draft, split, and snapshot-backed."""
    assert "code_dependencies/v2" in DRAFT_PACKAGE_DIRS
    validate_package(EVAL_ROOT, "code_dependencies/v2")
    package = EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2"
    cases = load_json(package / "cases.json")
    labels = load_json(package / "ground_truth.json")
    manifest = load_json(package / "manifest.json")
    requirements = load_json(package / "requirements.json")

    assert cases["temporal_label"] == "prospective"
    assert cases["frozen"] is False
    assert cases["dual_reviewed"] is False
    assert cases["acceptance_grade"] is False
    assert cases["approval_status"] == "draft"
    assert cases["eligible_core_count"] == 0
    assert [item["case_id"] for item in cases["cases"]] == list(PROSPECTIVE_IDS)
    assert [item["split"] for item in cases["cases"][:15]] == ["tuning"] * 15
    assert [item["split"] for item in cases["cases"][15:]] == ["held_out"] * 15
    assert all(item["temporal_label"] == "prospective" for item in cases["cases"])
    assert all(item["source_type"] == "proposed_change" for item in cases["cases"])
    assert all("historical" not in item["temporal_label"] for item in cases["cases"])
    assert cases["dataset_sha256"] == SHOPNOVA_SNAPSHOT_TREE
    assert labels["eligible_core_count"] == 0
    assert labels["approval_status"] == "draft"
    assert manifest["split"]["tuning_case_ids"] == list(TUNING_IDS)
    assert manifest["split"]["held_out_case_ids"] == list(HELD_OUT_IDS)
    assert "requirements.json" in manifest["files"]
    assert len(requirements["cases"]) == 30
    assert {item["case_id"] for item in requirements["cases"]} == set(PROSPECTIVE_IDS)
    readme = (package / "README.md").read_text(encoding="utf-8")
    assert "not a completed benchmark" in readme
    assert "prospective" in readme.lower()
    assert "not historical" in readme.lower()


def test_prospective_labels_cite_verified_snapshot_evidence() -> None:
    """Expected impacts stay draft and bind only verified snapshot hashes."""
    labels = load_json(
        EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json"
    )
    hashes = _snapshot_hashes()
    shopnova_manifest = load_json(
        EVAL_ROOT / "datasets" / "shopnova" / "source_snapshots" / "v1" / "manifest.json"
    )
    erpnext_manifest = load_json(
        EVAL_ROOT / "datasets" / "erpnext" / "source_snapshots" / "v1" / "manifest.json"
    )
    frappe_pin = load_json(
        EVAL_ROOT / "datasets" / "frappe" / "source_pins" / "v1" / "verification.json"
    )
    assert shopnova_manifest["content_tree_sha256"] == SHOPNOVA_SNAPSHOT_TREE
    assert erpnext_manifest["content_tree_sha256"] == ERPNEXT_SNAPSHOT_TREE
    assert frappe_pin["content_tree_sha256"] == FRAPPE_PIN_TREE

    cited_snapshots: set[str] = set()
    scored_tests = 0
    for item in labels["cases"]:
        assert item["status"] == "draft"
        assert item["review_status"] == "draft"
        assert item["approval_status"] == "draft"
        assert item["dual_reviewed"] is False
        assert item["owner_decision"] in (None, "")
        if item["case_id"] in EMPTY_REQUIRED_IMPACT_IDS:
            assert item["expected_impacts"] == []
        else:
            assert item["expected_impacts"]
        assert item["expected_dependencies"]
        assert "expected_tests" in item
        assert item["source_evidence"]
        assert "dual_review" in item["missing_evidence"]
        assert "freeze" in item["missing_evidence"]
        if item["expected_tests"]:
            scored_tests += 1
            assert all(
                test.startswith("erpnext/") or test.startswith("frappe/")
                for test in item["expected_tests"]
            )
        else:
            assert "shopnova_unit_tests" in item["missing_evidence"]
        for evidence in item["source_evidence"]:
            dataset = evidence["dataset"]
            path = evidence["path"]
            assert evidence["sha256"] == hashes[dataset][path]
            cited_snapshots.add(dataset)
            assert "/Users/" not in path
    assert cited_snapshots == {"shopnova", "erpnext", "frappe"}
    assert scored_tests >= 2
    assert all(
        "test_" not in path and not path.endswith("_test.py")
        for path in hashes["shopnova"]
    )


def test_prospective_prediction_inputs_exclude_gold_labels() -> None:
    """Prediction cases expose requirements without expected-impact fields."""
    package = EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2"
    loaded = load_prediction_cases(package)
    assert [item["case_id"] for item in loaded] == list(PROSPECTIVE_IDS)
    for item in loaded:
        assert item["query"]
        assert item["query_ref"].startswith(
            "benchmarks/code_dependencies/v2/requirements.json#"
        )
        assert "expected_impacts" not in item
        assert "expected_tests" not in item
        assert "source_evidence" not in item


def test_controlled_openapi_pairs_stay_separate_from_historical() -> None:
    """Controlled mutations use the valid public spec and stay unlabeled as historical."""
    validate_package(EVAL_ROOT, "api_contract/v2")
    cases = load_json(EVAL_ROOT / "benchmarks" / "api_contract" / "v2" / "cases.json")
    labels = load_json(
        EVAL_ROOT / "benchmarks" / "api_contract" / "v2" / "ground_truth.json"
    )
    historical_ids = [item["case_id"] for item in cases["historical_pairs"]]
    assert historical_ids == list(HISTORICAL_PAIR_IDS)
    assert all(
        item["revision_kind"] == "historical_public_revision_pair"
        for item in cases["historical_pairs"]
    )
    controlled = cases["controlled_pairs"]
    controlled_ids = [item["case_id"] for item in controlled]
    assert set(controlled_ids) == set(CONTROLLED_BREAKING + CONTROLLED_NON_BREAKING)
    assert set(controlled_ids).isdisjoint(HISTORICAL_PAIR_IDS)
    assert all(item["revision_kind"] == "controlled_revision_pair" for item in controlled)
    baseline = (
        EVAL_ROOT
        / "datasets"
        / "openapi"
        / "v2"
        / "specs"
        / "openai_8fc7f83b17d2c10bc2025ad503b5de55319e8d6b.yaml"
    )
    assert _sha256(baseline) == OPENAPI_8FC7_SHA256
    genuine_specs = {
        path.name for path in (EVAL_ROOT / "datasets" / "openapi" / "v2" / "specs").glob("*.yaml")
    }
    assert genuine_specs == {
        "openai_8fc7f83b17d2c10bc2025ad503b5de55319e8d6b.yaml",
        "openai_a9b863bda6f269a40990ef413a4cc5262dfecd63.yaml",
    }
    labeled = {item["case_id"]: item for item in labels["controlled_pairs"]}
    historical_labels = {item["case_id"]: item for item in labels["historical_pairs"]["pairs"]}
    assert historical_labels["openai-8fc7f83b-45a7d3cc"]["expected_breaking"] is False
    for case in controlled:
        candidate = EVAL_ROOT / case["candidate_spec"]
        assert case["baseline_spec"].endswith(
            "openai_8fc7f83b17d2c10bc2025ad503b5de55319e8d6b.yaml"
        )
        assert case["baseline_sha256"] == OPENAPI_8FC7_SHA256
        assert case["candidate_spec"].startswith("datasets/openapi/v2/controlled/")
        assert candidate.is_file()
        assert _sha256(candidate) == case["candidate_sha256"]
        spec, _url = read_from_filename(str(candidate))
        validate(spec)
        row = labeled[case["case_id"]]
        expected = case["case_id"] in CONTROLLED_BREAKING
        assert row["expected_breaking"] is expected
        assert row["status"] == "draft"
        assert row["approval_status"] == "draft"
        assert "oasdiff" not in row["label_source"].lower() or "not used" in row["label_source"]
        assert "dual_review" in row["missing_evidence"]
    records = case_records(cases)
    assert {item["case_id"] for item in records} == set(historical_ids) | set(controlled_ids)


def test_controlled_downstream_impacts_remain_unknown() -> None:
    """Absent consumer evidence stays UNKNOWN for controlled OpenAPI pairs."""
    validate_package(EVAL_ROOT, "api_downstream_impact/v2")
    cases = load_json(
        EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "v2" / "cases.json"
    )
    labels = load_json(
        EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "v2" / "ground_truth.json"
    )
    controlled = [
        item for item in cases["cases"] if item["api_group"] == "controlled_pairs"
    ]
    assert {item["api_case_id"] for item in controlled} == set(
        CONTROLLED_BREAKING + CONTROLLED_NON_BREAKING
    )
    by_id = {item["case_id"]: item for item in labels["cases"]}
    for item in controlled:
        row = by_id[item["case_id"]]
        assert row["downstream_impact"] == "UNKNOWN"
        assert row["claimed_downstream_impact"] is False
        assert row["expected_api_consumers"] == []
        assert row["expected_tests"] == []
        assert "api_consumers" in row["missing_evidence"]
        assert row["unknown_is_not_true_negative"] is True
    shopnova_sources = [
        item["path"]
        for item in load_json(
            EVAL_ROOT / "datasets" / "shopnova" / "source_snapshots" / "v1" / "manifest.json"
        )["files"]
    ]
    assert all("openapi" not in path.lower() for path in shopnova_sources)


def test_consolidated_review_reports_actual_eligible_counts() -> None:
    """One worksheet and readiness report record zero freeze-eligible prospective cases."""
    review = (EVAL_ROOT / "HUMAN_REVIEW.md").read_text(encoding="utf-8")
    inventory = (EVAL_ROOT / "INVENTORY.md").read_text(encoding="utf-8")
    raw = (EVAL_ROOT / "HUMAN_REVIEW.csv").read_bytes()
    assert b"\r\n" in raw
    with (EVAL_ROOT / "HUMAN_REVIEW.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert len(rows[0]) == 21
    historical_ids = {row[1] for row in rows[1:]}
    assert {"cia-SHN-662", "cia-SHN-681", "cia-SHN-938"} <= historical_ids
    assert "SHN-187" in historical_ids
    prospective_rows = [row for row in rows[1:] if row[0] == "code_dependencies.v2.prospective"]
    controlled_rows = [row for row in rows[1:] if row[0] == "api_contract.v2.controlled"]
    assert [row[1] for row in prospective_rows] == list(PROSPECTIVE_IDS)
    assert all(row[3] == "draft" for row in prospective_rows)
    assert all(row[4] == "false" for row in prospective_rows)
    assert all(row[19] == "" for row in prospective_rows)
    assert {row[1] for row in controlled_rows} == set(
        CONTROLLED_BREAKING + CONTROLLED_NON_BREAKING
    )
    assert all(row[4] == "false" for row in controlled_rows)
    assert all(row[19] == "" for row in controlled_rows)
    assert "Code dependencies prospective v2" in review
    assert "API contract controlled v2" in review
    assert "eligible freeze count is 0" in review.lower() or "eligible 0" in review.lower()
    assert "ShopNova snapshot has no unit tests" in review
    assert "prospective" in review.lower()
    assert "controlled" in review.lower()
    assert "not historical" in review.lower()
    assert "code_dependencies/v2" in inventory
    assert "controlled" in inventory.lower()
    payload = json.dumps(
        load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json")
    )
    assert "/Users/" not in payload
    assert "private/shopnova" not in payload
