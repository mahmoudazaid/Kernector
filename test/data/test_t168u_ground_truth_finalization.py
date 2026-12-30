"""t168u Ground Truth finalization contracts for #733."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from shared.validation.packages import load_json, validate_package

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"

OPENAPI_V1_MANIFEST_SHA256 = (
    "64a7bf1fa18cff1d2379dac10e10e94e70d7634d7aa477562fbf23df4e5c893d"
)
CHANGE_IMPACT_V1_ELIGIBILITY_SHA256 = (
    "864774ddf860bd6a3003efbf5d5b053076ad09e3a2f4086890156da25fe88b4f"
)
CHANGE_IMPACT_V1_CASES_SHA256 = (
    "9ad031c0ecae7abcea4aab64dcd41888a9e23164b08cbc203415cd604e2591e3"
)
CHANGE_IMPACT_V1_GT_SHA256 = (
    "c5e0d343b56317357a9f7e994bf49c0e6da08d8c2eeecbd2d13eccb2a0c37eb6"
)
HISTORICAL_DASHBOARD_SHA256 = (
    "0baa1ae7fd0644d4a4520a2a638087a7cc353455152dcfb7a59a6c2a59957309"
)
HISTORICAL_GRAPHIFY_SCORE_SHA256 = (
    "618095aaecc02cbc613188e1cde02c90ce988600d5093aaef8ce8370f7a26a84"
)
REPLACEMENT_CANDIDATES = ("SHN-662", "SHN-681", "SHN-938")


def _sha256(path: Path) -> str:
    """Return the SHA-256 hex digest of a file.

    Args:
        path (Path): File to hash.

    Returns:
        str: Lowercase hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_preserved_v1_packages_and_historical_results() -> None:
    """Existing dataset versions and historical results stay byte-identical."""
    assert (
        _sha256(EVAL_ROOT / "datasets" / "openapi" / "v1" / "manifest.json")
        == OPENAPI_V1_MANIFEST_SHA256
    )
    change_impact = EVAL_ROOT / "benchmarks" / "change_impact"
    assert _sha256(change_impact / "eligibility.json") == CHANGE_IMPACT_V1_ELIGIBILITY_SHA256
    assert _sha256(change_impact / "cases.json") == CHANGE_IMPACT_V1_CASES_SHA256
    assert _sha256(change_impact / "ground_truth.json") == CHANGE_IMPACT_V1_GT_SHA256
    assert (
        _sha256(
            EVAL_ROOT
            / "spikes"
            / "734"
            / "deliverables"
            / "733"
            / "history"
            / "previous_runs"
            / "733-t177u-prearchive-20261229T161951Z"
            / "comparative_dashboard.html"
        )
        == HISTORICAL_DASHBOARD_SHA256
    )
    assert (
        _sha256(
            EVAL_ROOT
            / "spikes"
            / "734"
            / "deliverables"
            / "733"
            / "rca"
            / "graphify"
            / "graphify_standalone_after_score.json"
        )
        == HISTORICAL_GRAPHIFY_SCORE_SHA256
    )
    eligibility = load_json(change_impact / "eligibility.json")
    assert eligibility["eligible_core_count"] == 0
    assert len(eligibility["cases"]) == 30


def test_unknown_api_consumer_impacts_are_not_not_applicable() -> None:
    """Absent consumer evidence is UNKNOWN, not NOT_APPLICABLE."""
    downstream = load_json(
        EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "ground_truth.json"
    )
    assert len(downstream["cases"]) == 52
    for item in downstream["cases"]:
        assert item["claimed_downstream_impact"] is False
        assert item["downstream_impact"] == "UNKNOWN"
        assert item["unknown_is_not_true_negative"] is True
        assert "api_consumers" in item["missing_evidence"]
        assert item["expected_api_consumers"] == []
    worksheet = (
        EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "review_worksheet.csv"
    ).read_text(encoding="utf-8")
    assert "UNKNOWN" in worksheet
    assert worksheet.count("NOT_APPLICABLE") == 0


def test_replacement_candidates_are_approved_as_candidates_only() -> None:
    """Owner-approved replacements stay candidates pending review and leakage checks."""
    inventory = load_json(
        EVAL_ROOT / "benchmarks" / "change_impact" / "v2" / "replacement_candidates.json"
    )
    assert inventory["approval_status"] == "candidates_only"
    assert inventory["inserted_into_current_30"] is False
    assert inventory["splits_changed"] is False
    assert [item["source_id"] for item in inventory["cases"]] == list(REPLACEMENT_CANDIDATES)
    for item in inventory["cases"]:
        assert item["owner_decision"] == "APPROVE_AS_REPLACEMENT_CANDIDATE"
        assert item["independent_review"] == "pending"
        assert item["leakage_check"] == "pending"
        assert item["eligible_core"] is False
        assert item["split"] is None
    labels = load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "cases.json")
    current_ids = {case["case_id"] for case in labels["cases"]}
    assert current_ids.isdisjoint(REPLACEMENT_CANDIDATES)


def test_change_impact_v2_does_not_fabricate_eligibility() -> None:
    """v2 inventories at least 30 candidates and keeps eligibility honest."""
    package = EVAL_ROOT / "benchmarks" / "change_impact" / "v2"
    validate_package(EVAL_ROOT, "change_impact/v2")
    cases = load_json(package / "cases.json")
    eligibility = load_json(package / "eligibility.json")
    labels = load_json(package / "ground_truth.json")

    assert cases["dataset_version"] == "v2"
    assert cases["frozen"] is False
    assert cases["dual_reviewed"] is False
    assert cases["acceptance_grade"] is False
    assert len(cases["cases"]) >= 30
    assert eligibility["eligible_core_count"] == 0
    assert eligibility["required_eligible_core_floor"] == 30
    assert eligibility["eligible_core_shortfall"] == 30
    assert labels["eligible_core_count"] == 0
    assert all(item["eligible_core"] is False for item in eligibility["cases"])
    assert all(item["review_status"] == "blocked_missing_evidence" for item in labels["cases"])
    assert {item["source_id"] for item in cases["cases"]} >= set(REPLACEMENT_CANDIDATES)
    replacements = [item for item in cases["cases"] if item["source_id"] in REPLACEMENT_CANDIDATES]
    assert all(item.get("split") in (None, "") for item in replacements)
    v1_ids = {
        item["source_id"]
        for item in load_json(EVAL_ROOT / "benchmarks" / "change_impact" / "cases.json")["cases"]
    }
    assert v1_ids <= {item["source_id"] for item in cases["cases"]}
    assert "snapshots were not reconstructed" in (package / "README.md").read_text(encoding="utf-8")


def test_openapi_v2_records_genuine_pairs_without_copying_v1_bytes() -> None:
    """v2 stores newly fetched genuine specs and references preserved v1 pairs."""
    dataset = EVAL_ROOT / "datasets" / "openapi" / "v2"
    meta = load_json(dataset / "dataset_meta.json")
    manifest = load_json(dataset / "manifest.json")
    v1_specs = {
        path.name: _sha256(path)
        for path in (EVAL_ROOT / "datasets" / "openapi" / "v1" / "specs").glob("*.yaml")
    }
    v2_specs = {
        path.name: _sha256(path)
        for path in (dataset / "specs").glob("*.yaml")
    }

    assert meta["acceptance_grade"] is False
    assert meta["dual_reviewed"] is False
    assert meta["preserves_dataset"] == "datasets/openapi/v1"
    assert set(v2_specs).isdisjoint(v1_specs)
    assert set(v2_specs.values()).isdisjoint(set(v1_specs.values()))
    for name, expected in meta["spec_sha256"].items():
        assert v2_specs[name] == expected
    pair_ids = {pair["pair_id"] for pair in manifest["pairs"]}
    assert "openai-8fc7f83b-45a7d3cc" in pair_ids
    assert "openai-45a7d3cc-5b2ca280" in {pair["pair_id"] for pair in manifest["preserved_v1_pairs"]}
    genuine = next(pair for pair in manifest["pairs"] if pair["pair_id"] == "openai-8fc7f83b-45a7d3cc")
    assert genuine["baseline_sha256"] == v2_specs[Path(genuine["baseline_spec"]).name]
    assert genuine["candidate_ref"].startswith("datasets/openapi/v1/specs/")
    labels = load_json(EVAL_ROOT / "benchmarks" / "api_contract" / "v2" / "ground_truth.json")
    labeled = next(pair for pair in labels["pairs"] if pair["pair_id"] == "openai-8fc7f83b-45a7d3cc")
    assert labeled["expected_breaking"] is False
    assert labeled["label_source"].startswith("Independent YAML structure review")
    assert "oasdiff" not in labeled["label_source"].lower() or "not used" in labeled["label_source"]
    assert labels["acceptance_grade"] is False
    consumers = load_json(
        EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "v2" / "ground_truth.json"
    )
    assert all(item["downstream_impact"] == "UNKNOWN" for item in consumers["cases"])
    assert all(item["claimed_downstream_impact"] is False for item in consumers["cases"])
    assert all(item["expected_api_consumers"] == [] for item in consumers["cases"])


def test_diagnostic_results_stay_separate_from_acceptance_grade() -> None:
    """Historical and diagnostic scores are not treated as acceptance-grade."""
    review = (EVAL_ROOT / "HUMAN_REVIEW.md").read_text(encoding="utf-8")
    inventory = (EVAL_ROOT / "INVENTORY.md").read_text(encoding="utf-8")
    labels = load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "ground_truth.json")
    api = load_json(EVAL_ROOT / "benchmarks" / "api_contract" / "manifest.json")

    assert labels["acceptance_grade"] is False
    assert api["acceptance_grade"] is False
    assert "acceptance-grade" in review
    assert "diagnostic" in review.lower()
    assert "not acceptance-grade" in inventory or "not acceptance grade" in inventory.lower()
    historical = json.loads(
        (
            EVAL_ROOT
            / "spikes"
            / "734"
            / "deliverables"
            / "733"
            / "rca"
            / "oasdiff"
            / "t137u_oasdiff_identity_score.json"
        ).read_text(encoding="utf-8")
    )
    assert historical["label"] == "diagnostic_not_acceptance_grade"


def test_consolidated_owner_checklist_lists_missing_data() -> None:
    """One owner-action checklist covers remaining missing data."""
    review = (EVAL_ROOT / "HUMAN_REVIEW.md").read_text(encoding="utf-8")
    assert "## Consolidated missing-data checklist" in review
    required = (
        "ShopNova corpus hash drift",
        "historical planning-time snapshots",
        "two independent human reviewers",
        "OpenAPI consumer evidence",
        "replacement candidate leakage",
        "eligible change-impact floor",
        "independent OpenAPI validation",
        "Graphify indexes",
        "do not reconstruct",
    )
    lowered = review.lower()
    for token in required:
        assert token.lower() in lowered
    assert "Review Batch 6" not in review
