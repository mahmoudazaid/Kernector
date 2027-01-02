"""Config F competitor sub-configs F1–F13 and competitive intelligence contracts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts.competitor_matrix import (
    ALLOWED_COMPETITOR_STATUSES,
    ALLOWED_EVIDENCE_TYPES,
    ALLOWED_KERNECTOR_STATUSES,
    ALLOWED_MARKET_ACTIONS,
    ALLOWED_OPPORTUNITY_CLASSES,
    COMPETITOR_CAPABILITY_KEYS,
    COMPETITOR_META,
    COMPETITOR_SUBCONFIGS,
    FEATURE_MATRIX_COMPETITORS,
    CompetitorMatrixError,
    load_and_validate_feature_matrix,
    validate_adoption_matrix,
    validate_competitor_evidence_row,
    validate_customer_matrix,
    validate_feature_matrix,
    validate_market_entry_matrix,
    validate_market_entry_recommendations,
    validate_market_presence_matrix,
    validate_pricing_matrix,
)
from contracts.freeze import ALLOWED_CONFIGS, FreezeContractError, validate_run_record_pins
from contracts.predictions import validate_prediction
from contracts.report import validate_phase1_report


SPIKE_ROOT = Path(__file__).resolve().parents[3] / "data" / "eval" / "spikes" / "734"
COMPETITORS_DIR = SPIKE_ROOT / "competitors"


def _full_pins(**overrides):
    base = {
        "config": "F1",
        "adapter_version": "0.1.0-f-doc",
        "dataset_sha256": "a" * 64,
        "commit_sha": "b" * 40,
        "working_tree_dirty": False,
        "model_id": "documentation-review",
        "model_version": "unpinned",
        "prompt_content_hashes": {"competitor_doc_review": "c" * 64},
        "decoding": {"temperature": 0.0, "top_p": 1.0, "max_tokens": 0},
        "retrieval_limit": 0,
        "assemble_token_budget": 0,
        "case_set_version": "v0-synthetic",
        "gt_freeze_id": None,
        "cluster_key": "epic",
        "ci_method": "cluster_bootstrap",
    }
    base.update(overrides)
    return base


def test_allowed_configs_include_f_subconfigs() -> None:
    for sub in COMPETITOR_SUBCONFIGS:
        assert sub in ALLOWED_CONFIGS
    assert "F" in ALLOWED_CONFIGS
    assert "G" in ALLOWED_CONFIGS


def test_competitor_subconfigs_are_f1_through_f13() -> None:
    assert COMPETITOR_SUBCONFIGS == tuple(f"F{i}" for i in range(1, 14))
    assert COMPETITOR_META["F11"]["name"] == "CAST Imaging"
    assert COMPETITOR_META["F12"]["name"] == "Xray AI Hub"
    assert COMPETITOR_META["F13"]["name"] == "SonarQube"


def test_run_record_pins_accept_f1_and_f5() -> None:
    assert validate_run_record_pins(_full_pins(config="F1")).config == "F1"
    assert validate_run_record_pins(_full_pins(config="F5")).config == "F5"


def test_run_record_pins_reject_unknown_f_variant() -> None:
    with pytest.raises(FreezeContractError, match="config"):
        validate_run_record_pins(_full_pins(config="F99"))


def test_prediction_accepts_f2_inconclusive_stub() -> None:
    pred = validate_prediction(
        {
            "case_id": "c-f2",
            "config": "F2",
            "adapter_version": "0.1.0-f-doc",
            "pins": {"config": "F2"},
            "impacts": [],
            "abstained_dimensions": [],
            "unsupported_dimensions": [
                "work_items",
                "requirements",
                "tests",
                "conflicts",
            ],
            "no_impact": False,
            "product_gaps": ["hands_on_access_unavailable", "report_inconclusive"],
        }
    )
    assert pred.config == "F2"


def test_phase1_report_accepts_config_f3() -> None:
    report = validate_phase1_report(
        {
            "config": "F3",
            "gt_status": "absent",
            "safety_hard_fail": False,
            "ci_method": "cluster_bootstrap",
            "cluster_key": "epic",
            "outcome": "Inconclusive",
        }
    )
    assert report.config == "F3"


def test_capability_keys_cover_required_differentiation_surface() -> None:
    required = {
        "planning_time_change_impact",
        "business_requirement_conflict_detection",
        "superseded_requirements_detection",
        "cross_source_evidence_discovery",
        "automatic_requirements_traceability",
        "cross_repository_dependency_analysis",
        "cross_team_producer_consumer_impact",
        "api_field_level_breaking_change_detection",
        "hypothetical_changes_without_two_revisions",
        "consumer_code_and_sdk_impact",
        "automated_and_manual_test_impact",
        "jira_xray_integration",
        "database_schema_change_impact",
        "proactive_jira_warnings",
        "evidence_provenance_and_freshness",
        "explicit_uncertainty_and_abstention",
        "mcp_and_external_ai_interoperability",
        "self_hosted_deployment",
        "byok_and_local_models",
        "authorization_and_data_isolation",
        "vendor_independence",
        "onboarding_effort",
        "pricing_and_tco",
    }
    assert required.issubset(set(COMPETITOR_CAPABILITY_KEYS))


def test_evidence_row_requires_source_url_and_type() -> None:
    row = validate_competitor_evidence_row(
        {
            "capability": "api_field_level_breaking_change_detection",
            "status": "VERIFIED_SUPPORTED",
            "source_url": "https://github.com/opticdev/optic/wiki/Prevent-Breaking-Changes",
            "product_version_or_verification_date": "2026-12-15",
            "evidence_description": "Optic breaking-changes ruleset documents field-level checks.",
            "evidence_type": "documentation",
            "verification_limitations": "Docs review only; no hands-on run in this spike.",
        }
    )
    assert row["status"] == "VERIFIED_SUPPORTED"
    assert row["evidence_type"] in ALLOWED_EVIDENCE_TYPES


def test_evidence_row_rejects_invented_status() -> None:
    with pytest.raises(CompetitorMatrixError, match="status"):
        validate_competitor_evidence_row(
            {
                "capability": "pricing_and_tco",
                "status": "CHEAPER_THAN_KERNECTOR",
                "source_url": "https://example.com",
                "product_version_or_verification_date": "2026-12-15",
                "evidence_description": "invented",
                "evidence_type": "documentation",
                "verification_limitations": "n/a",
            }
        )


def test_evidence_row_rejects_unknown_keys() -> None:
    with pytest.raises(CompetitorMatrixError, match="unknown evidence row keys"):
        validate_competitor_evidence_row(
            {
                "capability": "pricing_and_tco",
                "status": "UNKNOWN",
                "source_url": "https://example.com",
                "product_version_or_verification_date": "2026-12-15",
                "evidence_description": "ok",
                "evidence_type": "documentation",
                "verification_limitations": "n/a",
                "limitations": "wrong schema field",
            }
        )


def test_missing_docs_must_not_become_unsupported() -> None:
    """Absent documentation → UNKNOWN, never auto-UNSUPPORTED."""
    row = validate_competitor_evidence_row(
        {
            "capability": "business_requirement_conflict_detection",
            "status": "UNKNOWN",
            "source_url": "https://www.atlassian.com/software/rovo",
            "product_version_or_verification_date": "2026-12-15",
            "evidence_description": (
                "Public Rovo page does not clearly document requirement-conflict detection; "
                "status remains UNKNOWN (missing docs ≠ unsupported)."
            ),
            "evidence_type": "documentation",
            "verification_limitations": "Documentation silence; hands-on not performed.",
        }
    )
    assert row["status"] == "UNKNOWN"
    assert "VERIFIED_UNSUPPORTED" in ALLOWED_COMPETITOR_STATUSES


def test_feature_matrix_file_validates() -> None:
    path = COMPETITORS_DIR / "feature_matrix.json"
    assert path.is_file()
    matrix = load_and_validate_feature_matrix(path)
    assert set(matrix["competitors"].keys()) >= set(COMPETITOR_SUBCONFIGS)
    assert "F14" in matrix["competitors"]
    assert isinstance(matrix["execution_status"]["F14"], str)
    kernector = matrix["kernector"]
    for key in COMPETITOR_CAPABILITY_KEYS:
        assert kernector[key]["status"] in ALLOWED_KERNECTOR_STATUSES


def test_feature_matrix_rejects_incomplete_competitor() -> None:
    def _cell() -> dict:
        return {
            "status": "UNKNOWN",
            "source_url": "https://github.com/opticdev/optic/wiki",
            "product_version_or_verification_date": "2026-12-15",
            "evidence_description": "placeholder",
            "evidence_type": "documentation",
            "verification_limitations": "incomplete fixture",
        }

    competitors = {
        sub: {
            "name": sub,
            "priority": "P0",
            "capabilities": {key: _cell() for key in COMPETITOR_CAPABILITY_KEYS},
        }
        for sub in FEATURE_MATRIX_COMPETITORS
    }
    del competitors["F2"]["capabilities"]["pricing_and_tco"]
    raw = {
        "verification_date": "2026-12-15",
        "competitors": competitors,
        "kernector": {
            key: {"status": "PLANNED", "notes": "n/a"} for key in COMPETITOR_CAPABILITY_KEYS
        },
        "execution_status": {
            sub: "documentation_only" for sub in FEATURE_MATRIX_COMPETITORS
        },
    }
    with pytest.raises(CompetitorMatrixError, match="pricing_and_tco"):
        validate_feature_matrix(raw)


def test_market_entry_recommendations_file_validates() -> None:
    path = COMPETITORS_DIR / "market_entry_recommendations.json"
    assert path.is_file()
    recs = validate_market_entry_recommendations(
        json.loads(path.read_text(encoding="utf-8"))
    )
    assert len(recs["candidates"]) >= 6
    for candidate in recs["candidates"]:
        assert candidate["recommended_action"] in ALLOWED_MARKET_ACTIONS
        assert "customer_willingness_to_pay" not in candidate or candidate[
            "customer_willingness_to_pay"
        ] in {"deferred_to_725_343", "not_validated"}


def test_no_measured_benchmark_scores_invented_in_matrix() -> None:
    matrix = load_and_validate_feature_matrix(COMPETITORS_DIR / "feature_matrix.json")
    assert matrix.get("measured_benchmark_results") in (None, {}, "not_executed")
    exec_status = matrix.get("execution_status", {})
    for sub, status in exec_status.items():
        assert status in {
            "documentation_only",
            "blocked_no_access",
            "hands_on_pending",
            "inconclusive",
            "not_applicable_future",
        }, sub


def test_verification_date_is_current_pass() -> None:
    matrix = load_and_validate_feature_matrix(COMPETITORS_DIR / "feature_matrix.json")
    assert matrix["verification_date"] == "2026-12-30"
    assert "2026-03-15" not in json.dumps(matrix)


def test_sealights_evidence_uses_tricentis_docs() -> None:
    matrix = load_and_validate_feature_matrix(COMPETITORS_DIR / "feature_matrix.json")
    f8 = matrix["competitors"]["F8"]
    assert "docs.tricentis.com" in f8["official_url"]
    impact = f8["capabilities"]["automated_and_manual_test_impact"]
    assert impact["status"] == "VERIFIED_PARTIAL"
    assert "docs.tricentis.com" in impact["source_url"]
    assert f8["capabilities"]["self_hosted_deployment"]["status"] == "VERIFIED_UNSUPPORTED"


def test_f1_vendor_independence_revalidated() -> None:
    matrix = load_and_validate_feature_matrix(COMPETITORS_DIR / "feature_matrix.json")
    f1 = matrix["competitors"]["F1"]["capabilities"]
    assert f1["vendor_independence"]["status"] == "VERIFIED_UNSUPPORTED"
    assert f1["self_hosted_deployment"]["status"] == "VERIFIED_PARTIAL"
    assert "data-center" in f1["self_hosted_deployment"]["source_url"]


def test_market_presence_customer_pricing_adoption_entry_validate() -> None:
    presence = validate_market_presence_matrix(
        json.loads((COMPETITORS_DIR / "market_presence_matrix.json").read_text())
    )
    assert set(presence["competitors"]) == set(COMPETITOR_SUBCONFIGS)

    customers = validate_customer_matrix(
        json.loads((COMPETITORS_DIR / "customer_matrix.json").read_text())
    )
    assert len(customers["customers"]) >= 5
    assert all(c["paid_usage"] in {"confirmed", "unconfirmed", "unknown"} for c in customers["customers"])

    pricing = validate_pricing_matrix(
        json.loads((COMPETITORS_DIR / "pricing_matrix.json").read_text())
    )
    assert set(pricing["competitors"]) == set(COMPETITOR_SUBCONFIGS)

    adoption = validate_adoption_matrix(
        json.loads((COMPETITORS_DIR / "adoption_matrix.json").read_text())
    )
    assert set(adoption["competitors"]) == set(COMPETITOR_SUBCONFIGS)

    distribution = validate_adoption_matrix(
        json.loads((COMPETITORS_DIR / "distribution_matrix.json").read_text())
    )
    assert set(distribution["competitors"]) == set(COMPETITOR_SUBCONFIGS)

    entry = validate_market_entry_matrix(
        json.loads((COMPETITORS_DIR / "market_entry_matrix.json").read_text())
    )
    assert len(entry["opportunities"]) >= 8
    for opp in entry["opportunities"]:
        assert opp["opportunity_class"] in ALLOWED_OPPORTUNITY_CLASSES
        assert opp["customer_willingness_to_pay"] in {
            "deferred_to_725_343",
            "not_validated",
        }


def test_unknown_coverage_not_artificially_zero() -> None:
    matrix = load_and_validate_feature_matrix(COMPETITORS_DIR / "feature_matrix.json")
    cov = matrix.get("unknown_coverage") or {}
    updated = cov.get("updated_f1_f13") or {}
    assert updated.get("cells", 0) > 0
    assert updated.get("pct", 100) < 100
