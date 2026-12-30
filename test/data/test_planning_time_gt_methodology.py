"""Regression checks for planning-time code-dependency Ground Truth methodology."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from shared.scoring.code_dependency_methodology import (
    impact_gold_entities,
    possible_impact_entities,
    retrieval_gold_files,
    score_code_dependency_case,
    score_set_overlap,
)
from shared.validation.code_dependency_methodology import (
    HISTORICAL_DASHBOARD_SHA256,
    HISTORICAL_SCORE_SHA256,
    assert_code_dependency_methodology,
    assert_historical_scores_preserved,
)
from shared.validation.packages import load_json, validate_package

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ROOT = REPO_ROOT / "data" / "eval"
PACKAGE_DIR = EVAL_ROOT / "benchmarks" / "code_dependencies"


def _case(case_id: str) -> dict:
    """Load one Ground Truth case.

    Args:
        case_id (str): Case identifier.

    Returns:
        dict: Ground Truth record.
    """
    labels = load_json(PACKAGE_DIR / "ground_truth.json")
    return next(case for case in labels["cases"] if case["case_id"] == case_id)


def _shn187() -> dict:
    """Load the SHN-187 Ground Truth case.

    Returns:
        dict: SHN-187 Ground Truth record.
    """
    return _case("SHN-187")


def _package_labels() -> dict:
    """Load the code-dependencies Ground Truth package.

    Returns:
        dict: Package Ground Truth document.
    """
    return load_json(PACKAGE_DIR / "ground_truth.json")


def test_required_impact_without_existing_coverage_implementation() -> None:
    """Required impact does not require the requested feature to exist."""
    case = _shn187()
    rubric = load_json(PACKAGE_DIR / "rubric.json")

    assert rubric["label_categories"]["required_impact"]["requires_existing_implementation"] is False
    assert rubric["methodology"]["implementation_required_for_expected_impact"] is False
    assert case["required_impact"]["implementation_required"] is False
    assert set(case["expected_impacted_source_files"]) == {
        "shopnova/api.py",
        "shopnova/public/js/sre_list.js",
    }
    assert case["expected_functions"] == []
    assert "shopnova/public/js/sre_list.js:onload" in possible_impact_entities(case)
    assert "shopnova/public/js/sre_list.js:onload" not in impact_gold_entities(case)
    assert "shopnova/public/js/sre_list.js:item_code" in possible_impact_entities(case)


def test_possible_impacts_are_not_mandatory_recall_targets() -> None:
    """Possible impacts are neither false negatives nor false positives."""
    case = _shn187()
    gold = impact_gold_entities(case)
    possible = possible_impact_entities(case)

    only_required = score_code_dependency_case(case, predicted_impact=gold)["end_to_end_impact"]
    with_possible = score_code_dependency_case(case, predicted_impact=gold + possible)[
        "end_to_end_impact"
    ]

    assert possible and not set(possible) & set(gold)
    assert only_required["false_negative"] == 0
    assert with_possible["false_positive"] == 0
    assert with_possible["true_positive"] == only_required["true_positive"] == len(gold)
    assert with_possible["possible_matched"] == possible


def test_linked_tests_are_labeled_without_revision_pairs() -> None:
    """Expected test impacts come from linked Jira tests."""
    case = _shn187()

    assert case["observed_changes"]["revision_pairs"] == []
    assert case["expected_impacted_tests"] == ["SHN-502"]
    assert "SHN-508" in case["possible_impact"]["tests"]
    assert case["supporting_evidence"]["tests"] == ["SHN-507"]
    assert case["test_coverage_review"]["uncovered_acceptance_criteria"]
    scored = score_code_dependency_case(case, predicted_impact=["SHN-507", "SHN-9999"])
    assert scored["end_to_end_impact"]["false_positive"] == 1
    assert scored["end_to_end_impact"]["unknown_abstained"] == ["SHN-9999"]


def test_supporting_evidence_is_not_direct_impact() -> None:
    """Supporting evidence explains impact without counting as expected impact gold."""
    case = _shn187()
    gold = impact_gold_entities(case)
    supporting_files = set(case["supporting_evidence"]["files"])

    assert "shopnova/hooks.py" in supporting_files
    assert "shopnova/hooks.py" not in case["expected_impacted_source_files"]
    assert "shopnova/hooks.py" not in gold
    assert (
        "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.json"
        in supporting_files
    )
    assert (
        "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.json"
        not in case["expected_impacted_source_files"]
    )
    scored = score_code_dependency_case(
        case,
        predicted_impact=["shopnova/hooks.py"],
    )
    assert "shopnova/hooks.py" not in impact_gold_entities(case)
    assert scored["end_to_end_impact"]["false_positive"] == 1
    assert scored["end_to_end_impact"]["true_positive"] == 0


def test_verified_dependency_is_not_automatically_impacted() -> None:
    """A verified dependency edge does not make both endpoints expected impact."""
    case = _shn187()
    gold = set(impact_gold_entities(case))
    edges = case["verified_dependencies"]["edges"]
    hooks_edge = next(
        edge
        for edge in edges
        if edge["source_file"] == "shopnova/hooks.py"
        and edge["target_file"] == "shopnova/public/js/sre_list.js"
    )

    assert hooks_edge["relationship"] == "doctype_list_js"
    assert "shopnova/public/js/sre_list.js" in gold
    assert "shopnova/hooks.py" not in gold
    assert all(edge.get("relationship") != "whitelisted_method" for edge in edges)
    assert case["method_exposures"][0]["is_dependency_edge"] is False


def test_unknown_impacts_are_distinct_from_not_applicable() -> None:
    """Unknown impact is abstained; NOT_APPLICABLE cases stay unscored."""
    case = _shn187()
    unknown = score_set_overlap(
        ["expected_impacted_tests"],
        [],
        unknown=["expected_impacted_tests"],
    )
    not_applicable = score_set_overlap(
        ["shopnova/api.py"],
        ["shopnova/api.py"],
        applicability="NOT_APPLICABLE",
    )
    labels = _package_labels()
    blocked_cases = [
        item for item in labels["cases"] if item.get("applicability") == "NOT_APPLICABLE"
    ]

    unknown_case = score_code_dependency_case(
        _case("SHN-738"), predicted_impact=["shopnova/api.py"]
    )["end_to_end_impact"]
    unknown_tests = score_code_dependency_case(
        _case("SHN-1037"), predicted_impact=["SHN-9999"]
    )["end_to_end_impact"]

    assert unknown_case["scored"] is False
    assert unknown_case["reason"] == "unknown"
    assert unknown_case["true_negative"] == 0
    assert unknown_tests["false_positive"] == 0
    assert unknown_tests["unknown_abstained"] == ["SHN-9999"]
    assert case["unknown_impacts"]["status"] == "unknown"
    assert case["unknown_impacts"]["true_negative"] is False
    assert unknown["true_negative"] == 0
    assert unknown["unknown_is_not_true_negative"] is True
    assert unknown["scored"] is True
    assert not_applicable["scored"] is False
    assert not_applicable["reason"] == "NOT_APPLICABLE"
    assert blocked_cases
    assert all(item["applicability"] != "unknown" for item in blocked_cases)


def test_candidate_inventory_is_excluded_from_impacted_labels() -> None:
    """Candidate function inventory is not copied into expected impact gold."""
    case = _shn187()
    gold = set(impact_gold_entities(case))
    inventory = set(case["candidate_function_inventory"])

    assert case["candidate_function_inventory_equals_expected"] is False
    assert set(case["expected_functions"]).issubset(inventory)
    assert inventory != set(case["expected_functions"])
    assert "shopnova/public/js/sre_list.js:onload" in inventory
    assert "shopnova/public/js/sre_list.js:onload" not in gold
    assert "shopnova/public/js/sre_list.js:ensure_delivered_column" in inventory
    assert "shopnova/public/js/sre_list.js:ensure_delivered_column" not in gold
    assert (
        "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.py:get_available_qty_to_reserve"
        in inventory
    )
    assert (
        "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.py:get_available_qty_to_reserve"
        not in gold
    )


def test_historical_benchmark_results_are_not_overwritten() -> None:
    """Pinned historical scores and dashboard remain unchanged."""
    score = (
        EVAL_ROOT
        / "spikes"
        / "734"
        / "deliverables"
        / "733"
        / "rca"
        / "graphify"
        / "graphify_standalone_after_score.json"
    )
    dashboard = (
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

    assert_historical_scores_preserved(EVAL_ROOT)
    assert hashlib.sha256(score.read_bytes()).hexdigest() == HISTORICAL_SCORE_SHA256
    assert hashlib.sha256(dashboard.read_bytes()).hexdigest() == HISTORICAL_DASHBOARD_SHA256
    rubric = load_json(PACKAGE_DIR / "rubric.json")
    assert rubric["methodology"]["historical_scores_may_influence_ground_truth"] is False
    case = _shn187()
    assert case["label_provenance"]["previous_benchmark_scores_used"] is False
    labels = _package_labels()
    assert labels["frozen"] is False
    assert labels["approval_status"] == "draft"


def test_code_dependency_package_passes_methodology_validation() -> None:
    """Package validation enforces the corrected methodology without freezing."""
    validate_package(EVAL_ROOT, "code_dependencies")
    assert_code_dependency_methodology(EVAL_ROOT, PACKAGE_DIR)
    labels = _package_labels()
    assert len(labels["cases"]) == 30
    assert all(case["required_impact"]["label"] == "REQUIRED_IMPACT" for case in labels["cases"])


def test_review_worksheet_batches_and_audit_history() -> None:
    """The worksheet covers all cases in batches and keeps prior decisions as audit."""
    with (PACKAGE_DIR / "review_worksheet.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    case = _shn187()

    assert len(rows) == 30
    assert [row["case_id"] for row in rows[:5]] == [
        "SHN-187",
        "SHN-533",
        "SHN-337",
        "SHN-1023",
        "SHN-1025",
    ]
    assert [row["Owner decision"] for row in rows[:25]] == [
        "APPROVE",
        "APPROVE",
        "APPROVE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "APPROVE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_CORRECTIONS",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
        "NEEDS_EVIDENCE",
    ]
    assert [row["case_id"] for row in rows[5:25]] == [
        "SHN-1026",
        "SHN-1027",
        "SHN-1031",
        "SHN-1034",
        "SHN-1037",
        "SHN-1038",
        "SHN-1039",
        "SHN-1040",
        "SHN-1041",
        "SHN-1056",
        "SHN-508",
        "SHN-1012",
        "SHN-1013",
        "SHN-1014",
        "SHN-1028",
        "SHN-1042",
        "SHN-1044",
        "SHN-738",
        "SHN-1024",
        "SHN-1030",
    ]
    assert all(not row["reviewer_a_decision"] for row in rows)
    assert all(not row["reviewer_b_decision"] for row in rows)
    assert [row["Owner decision"] for row in rows[25:]] == ["NEEDS_EVIDENCE"] * 5
    assert all(row["review_status"] == "draft" for row in rows)
    assert [row["review_readiness"] for row in rows[3:5]] == ["NEEDS_EVIDENCE"] * 2
    for column in (
        "jira_requirement",
        "required_impacts",
        "possible_impacts",
        "supporting_evidence",
        "verified_dependencies",
        "expected_impacted_tests",
        "missing_evidence",
        "previous_vs_corrected_labels",
        "source_references",
        "recommended_review_decision",
    ):
        assert all(row[column] for row in rows), column
    assert case["reviewer_decision"] == ""
    assert [entry["decision"] for entry in case["review_audit_history"]] == [
        "NEEDS_EVIDENCE",
        "APPROVE_WITH_CORRECTIONS",
        "APPROVE_WITH_CORRECTIONS",
        "APPROVE",
    ]
    assert case["review_audit_history"][-2]["applies_to_current_labels"] is False
    for case_id in ("SHN-187", "SHN-337", "SHN-1037"):
        approved = _case(case_id)
        latest = approved["review_audit_history"][-1]
        assert latest["decision"] == "APPROVE"
        assert latest["applies_to_current_labels"] is True
        assert latest["label_version"] == approved["label_version"]
        assert "owner_review_of_proposed_labels" not in approved["missing_evidence"]
    shn337 = _case("SHN-337")
    assert shn337["expected_impacted_source_files"] == ["shopnova/public/js/sre_list.js"]
    assert "shopnova/public/js/sre_list.js:onload" in shn337["possible_impact"]["entities"]
    assert "shopnova/api.py" in shn337["possible_impact"]["entities"]
    shn533 = _case("SHN-533")
    assert shn533["review_audit_history"][-1]["decision"] == "APPROVE"
    assert shn533["review_audit_history"][-1]["applies_to_current_labels"] is True
    for case_id in (
        "SHN-1023",
        "SHN-1025",
        "SHN-1026",
        "SHN-1027",
        "SHN-1031",
        "SHN-1034",
        "SHN-1038",
        "SHN-1039",
        "SHN-1040",
        "SHN-1041",
        "SHN-1056",
        "SHN-1012",
        "SHN-1013",
        "SHN-1014",
        "SHN-1028",
        "SHN-1042",
        "SHN-1044",
        "SHN-738",
        "SHN-1024",
        "SHN-1030",
    ):
        blocked = _case(case_id)
        assert blocked["status"] == "draft"
        assert "impact" in blocked["unknown_impacts"]["scopes"]
        assert blocked["review_audit_history"][-1]["decision"] == "NEEDS_EVIDENCE"
        scored = score_code_dependency_case(
            blocked, predicted_impact=blocked["expected_impacted_source_files"]
        )
        assert scored["end_to_end_impact"]["scored"] is False


def test_title_only_applicability_is_unknown() -> None:
    """An unconfirmed NOT_APPLICABLE proposal is scored as unknown."""
    case = _case("SHN-1031")

    scored = score_code_dependency_case(
        case,
        predicted_retrieval=["shopnova/api.py"],
        predicted_dependencies=["a->b->c"],
        predicted_impact=["shopnova/api.py"],
    )

    assert case["applicability_status"] == "unconfirmed"
    assert case["review_audit_history"][-1]["rationale"] == (
        "Title alone does not establish NOT_APPLICABLE."
    )
    assert case["previous_proposed_labels"]["verified_non_impacted_targets"]
    assert case["verified_non_impacted_targets"] == []
    for result in scored.values():
        assert result["scored"] is False
        assert result["reason"] == "unknown"
        assert result["true_negative"] == 0
        assert result["unknown_abstained"]


def test_unconfirmed_applicability_clears_unverified_targets() -> None:
    """Owner-unconfirmed applicability keeps all scoring dimensions unknown."""
    case = _case("SHN-1056")

    scored = score_code_dependency_case(
        case,
        predicted_retrieval=["shopnova/api.py"],
        predicted_dependencies=["a->b->c"],
        predicted_impact=["shopnova/api.py"],
    )

    assert case["applicability"] == "NOT_APPLICABLE"
    assert case["applicability_status"] == "unconfirmed"
    assert case["review_audit_history"][-1]["rationale"] == "Applicability is unconfirmed."
    assert case["previous_proposed_labels"]["verified_non_impacted_targets"]
    assert case["verified_non_impacted_targets"] == []
    assert case["verified_unaffected_targets"] == []
    assert case["unrelated_evidence"]["entities"] == []
    for result in scored.values():
        assert result["scored"] is False
        assert result["reason"] == "unknown"
        assert result["true_negative"] == 0
        assert result["unknown_abstained"]


def test_batch_3_owner_corrections_preserve_retrieval_and_dependencies() -> None:
    """Batch 3 moves implementation-dependent entities to possible without dropping retrieval."""
    refresh = "shopnova/public/js/stock_item_ops.js:refresh"
    schema = "shopnova/shopnova/doctype/sn_warehouse_transfer_link/sn_warehouse_transfer_link.json"

    for case_id in ("SHN-1038", "SHN-1039"):
        case = _case(case_id)
        assert case["expected_impacted_source_files"] == ["shopnova/public/js/stock_item_ops.js"]
        assert case["expected_functions"] == []
        assert refresh in case["possible_impact"]["entities"]
        assert refresh not in impact_gold_entities(case)
        assert "shopnova/public/js/stock_item_ops.js" in retrieval_gold_files(case)
        assert case["verified_dependencies"]["edges"]

    for case_id in ("SHN-1040", "SHN-1041"):
        case = _case(case_id)
        assert case["expected_impacted_source_files"] == []
        assert schema in case["possible_impact"]["entities"]
        assert case["verified_retrieval_files"] == [schema]
        assert schema in retrieval_gold_files(case)
        assert "erpnext/stock/doctype/warehouse/warehouse.json" in retrieval_gold_files(case)
        assert case["verified_dependencies"]["edges"]
        assert case["supporting_evidence"]["files"] == [
            "erpnext/stock/doctype/warehouse/warehouse.json"
        ]


def test_batch_4_excluded_cases_are_not_true_negatives() -> None:
    """Test-evidence and diagnostic cases are excluded without becoming negatives."""
    roles = {
        "SHN-508": "test_evidence",
        "SHN-1012": "diagnostic",
        "SHN-1013": "diagnostic",
        "SHN-1014": "diagnostic",
    }

    for case_id, role in roles.items():
        case = _case(case_id)
        scored = score_code_dependency_case(
            case,
            predicted_retrieval=["shopnova/api.py"],
            predicted_dependencies=["a->b->c"],
            predicted_impact=["shopnova/api.py"],
        )

        assert case["case_role"] == role
        assert case["acceptance_scoring_included"] is False
        assert case["applicability"] == "APPLICABLE"
        assert case["verified_dependencies"]["edges"]
        assert case["independent_source_references"]
        assert case["previous_proposed_labels"]["t165u_reviewed_labels"]
        for result in scored.values():
            assert result["scored"] is False
            assert result["reason"] == "excluded_from_acceptance_scoring"
            assert result["true_negative"] == 0
            assert result["unknown_is_not_true_negative"] is True

    evidence = _case("SHN-508")
    assert evidence["test_evidence_for"] == ["SHN-187"]
    assert impact_gold_entities(evidence) == []
    assert possible_impact_entities(evidence) == []
    assert "SHN-508" in evidence["supporting_evidence"]["tests"]
    assert "shopnova/public/js/sre_list.js" in retrieval_gold_files(evidence)
    assert evidence["review_audit_history"][-1]["decision"] == "NEEDS_CORRECTIONS"
    for case_id in ("SHN-1012", "SHN-1013", "SHN-1014"):
        diagnostic = _case(case_id)
        previous = diagnostic["previous_proposed_labels"]["t165u_reviewed_labels"]
        assert diagnostic["required_impact"]["entities"] == previous["required"]
        assert diagnostic["label_version"] == previous["label_version"]


def test_shn1028_reuses_routing_checklist_and_moves_refresh() -> None:
    """SHN-1028 moves refresh to possible and reuses the routing checklist item."""
    case = _case("SHN-1028")
    refresh = "shopnova/public/js/stock_item_ops.js:refresh"
    items = _package_labels()["evidence_checklist"]["items"]
    routing = [item for item in items if "SHN-1028" in item["cases"]]

    assert case["expected_impacted_source_files"] == ["shopnova/public/js/stock_item_ops.js"]
    assert case["expected_functions"] == []
    assert refresh in case["possible_impact"]["functions"]
    assert [item["id"] for item in routing] == ["routing_data_source"]
    assert case["verified_dependencies"]["edges"]


def test_batch_5_records_owner_dispositions_as_needs_evidence() -> None:
    """Batch 5 records owner dispositions without approving or scoring impact."""
    for case_id in ("SHN-1042", "SHN-1044", "SHN-738", "SHN-1024", "SHN-1030"):
        case = _case(case_id)
        entry = case["review_audit_history"][-1]
        assert entry["source"] == "owner_decision_t166u"
        assert entry["owner_disposition_only"] is True
        assert entry["dual_reviewed"] is False
        assert case["acceptance_grade"] is False
        assert case["previous_proposed_labels"]["t166u_reviewed_labels"]

    refresh = "shopnova/public/js/stock_item_ops.js:refresh"
    shn1042 = _case("SHN-1042")
    assert refresh in shn1042["possible_impact"]["functions"]
    assert refresh not in impact_gold_entities(shn1042)
    assert shn1042["expected_functions"] == []
    assert "routing_data_source_not_in_snapshot" in shn1042["missing_evidence"]
    assert "details_view_host_unconfirmed" in shn1042["missing_evidence"]
    assert "case_specific_acceptance_criteria_missing" in shn1042["missing_evidence"]

    shn1044 = _case("SHN-1044")
    previous = shn1044["previous_proposed_labels"]["t166u_reviewed_labels"]
    conflict = shn1044["review_preparation"]["unresolved_conflicts"][0]
    assert shn1044["required_impact"]["entities"] == previous["required"]
    assert shn1044["required_impact"]["approval_status"] == "unapproved_draft_candidates"
    assert conflict["issues"] == ["SHN-563", "SHN-703"]
    assert conflict["status"] == "unresolved"
    assert conflict["governing_requirement"] is None

    shn738 = _case("SHN-738")
    assert "jira_description_and_acceptance_criteria_missing" in shn738["missing_evidence"]
    assert "impact_surface_unknown" in shn738["missing_evidence"]

    predictions = {
        "predicted_retrieval": ["shopnova/api.py"],
        "predicted_dependencies": ["a->b->c"],
        "predicted_impact": ["shopnova/api.py"],
    }
    shn1024 = _case("SHN-1024")
    assert shn1024["case_role"] == "diagnostic"
    assert shn1024["acceptance_scoring_included"] is False
    assert "stock_availability_api_contract_not_in_snapshot" in shn1024["missing_evidence"]
    assert shn1024["review_preparation"]["unresolved_duplication"] == {
        "potential_duplicate_of": "SHN-1064",
        "status": "unresolved",
    }
    for result in score_code_dependency_case(shn1024, **predictions).values():
        assert result["reason"] == "excluded_from_acceptance_scoring"
        assert result["true_negative"] == 0

    shn1030 = _case("SHN-1030")
    withdrawn = shn1030["previous_proposed_labels"]["t166u_reviewed_labels"]
    assert shn1030["applicability"] == "UNCONFIRMED"
    assert shn1030["applicability_status"] == "unconfirmed"
    assert shn1030["unrelated_evidence"]["entities"] == []
    assert shn1030["verified_non_impacted_targets"] == []
    assert shn1030["verified_unaffected_targets"] == []
    assert withdrawn["applicability"] == "NOT_APPLICABLE"
    assert withdrawn["unrelated_evidence"]["entities"]
    assert "scope_evidence_missing" in shn1030["missing_evidence"]
    assert "possible_overlap_with_SHN-348" in shn1030["missing_evidence"]
    for result in score_code_dependency_case(shn1030, **predictions).values():
        assert result["reason"] == "unknown"
        assert result["true_negative"] == 0


def test_shn1036_empty_retrieval_gold_remains_unscored() -> None:
    """Empty retrieval gold stays unscored and is not a true negative."""
    case = _case("SHN-1036")
    empty_gold = score_set_overlap(["shopnova/api.py"], [])
    scored = score_code_dependency_case(
        case,
        predicted_retrieval=["shopnova/api.py"],
        predicted_dependencies=["a->b->c"],
        predicted_impact=["shopnova/api.py"],
    )
    retrieval = scored["retrieval"]
    dependencies = scored["dependency_accuracy"]

    assert retrieval_gold_files(case) == []
    assert empty_gold["scored"] is True
    assert retrieval["scored"] is False
    assert retrieval["reason"] == "empty_gold"
    assert retrieval["true_negative"] == 0
    assert retrieval["true_positive"] == 0
    assert retrieval["false_positive"] == 0
    assert retrieval["false_negative"] == 0
    assert dependencies["scored"] is True
    assert scored["end_to_end_impact"]["scored"] is False
    assert scored["end_to_end_impact"]["reason"] == "unknown"


def test_batch_6_records_owner_dispositions_as_needs_evidence() -> None:
    """Batch 6 records owner dispositions without approving or scoring impact."""
    predictions = {
        "predicted_retrieval": ["shopnova/api.py"],
        "predicted_dependencies": ["a->b->c"],
        "predicted_impact": ["shopnova/api.py"],
    }
    for case_id in ("SHN-1032", "SHN-1033", "SHN-1036", "SHN-1043", "SHN-1052"):
        case = _case(case_id)
        entry = case["review_audit_history"][-1]
        assert entry["source"] == "owner_decision_t168u"
        assert entry["decision"] == "NEEDS_EVIDENCE"
        assert entry["owner_disposition_only"] is True
        assert entry["dual_reviewed"] is False
        assert entry["applies_to_current_labels"] is True
        assert entry["label_version"] == case["label_version"]
        assert case["review_status"] == "draft"
        assert case["status"] == "draft"
        assert case["acceptance_grade"] is False
        assert "owner_review_of_proposed_labels" in case["missing_evidence"]
        assert case["previous_proposed_labels"]["t168u_reviewed_labels"]
        assert case["reviewer_decision"] in ("", None)

    labels = _package_labels()
    assert labels["methodology_review"]["sixth_review_batch"] == (
        "SHN-1032,SHN-1033,SHN-1036,SHN-1043,SHN-1052"
    )
    shn1036 = _case("SHN-1036")
    for result in score_code_dependency_case(shn1036, **predictions).values():
        if result["reason"] == "empty_gold":
            assert result["scored"] is False
            assert result["true_negative"] == 0


def test_evidence_checklist_covers_missing_snapshot_sources() -> None:
    """Missing snapshot data sources are requested once on the evidence checklist."""
    labels = _package_labels()
    checklist = labels["evidence_checklist"]
    tokens = {
        token
        for case in labels["cases"]
        for token in case["missing_evidence"]
        if str(token).endswith("_not_in_snapshot")
    }
    covered = {item["missing_evidence"] for item in checklist["items"]}

    assert tokens == covered
    assert {item["id"] for item in checklist["items"]} == {
        "throughput_units_per_hour",
        "priority_queue",
        "handshake_telemetry",
        "routing_data_source",
        "stock_availability_api_contract",
        "nginx_configuration",
    }
    assert all(item["status"] == "open" for item in checklist["items"])


def test_snapshot_pins_case_ids_and_splits_are_unchanged() -> None:
    """Relabeling keeps case identity, splits and snapshot hashes."""
    manifest = load_json(PACKAGE_DIR / "manifest.json")
    split = manifest["split"]
    cases = _package_labels()["cases"]
    trees = {
        "shopnova": "b3789fbbe27f31fe4704a92b94c193bf6cab056173dcd957e9200035b5291d0b",
        "erpnext": "78f557de19a8050400b8f671e32e3a1d9265b7605fa2e9d33e56bf91afb6c696",
    }

    assert [case["case_id"] for case in cases] == (
        split["tuning_case_ids"] + split["held_out_case_ids"]
    )
    assert (
        hashlib.sha256((PACKAGE_DIR / "cases.json").read_bytes()).hexdigest()
        == "dfc691066dfe19af90804da45c4946e6953df14a196630b2f7dcc14cb2e225e4"
    )
    for repo, tree in trees.items():
        snapshot = load_json(EVAL_ROOT / "datasets" / repo / "source_snapshots" / "v1" / "manifest.json")
        assert snapshot["content_tree_sha256"] == tree
    for case in cases:
        for ref in case["independent_source_references"]:
            assert ref["snapshot_content_tree_sha256"] == trees[ref["repository"]]
