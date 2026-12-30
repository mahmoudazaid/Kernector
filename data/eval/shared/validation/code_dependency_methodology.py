"""Validate planning-time code-dependency Ground Truth methodology.

The checks keep expected impact, supporting evidence, verified dependencies,
unknown impacts, and historical scores distinct. Passing them does not
approve labels or freeze Ground Truth.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from shared.schemas.code_dependency_methodology import (
    EVALUATION_MODES,
    EXCLUDED_CASE_ROLES,
    IMPACT_LABELS,
    LABEL_CATEGORIES,
    NOT_APPLICABLE_STATUS,
    NOT_A_DEPENDENCY_EDGE,
    PILOT_CASE_ID,
    REVIEW_BATCH_SIZE,
    REVIEW_READINESS,
    REVIEWED_CASE_ORDER,
    SCORING_DIMENSIONS,
    TEST_EVIDENCE_ROLE,
    UNCONFIRMED_APPLICABILITY,
    UNCONFIRMED_APPLICABILITY_VALUE,
)
from shared.validation.lifecycle import PackageValidationError, load_json

HISTORICAL_SCORE_SHA256 = (
    "618095aaecc02cbc613188e1cde02c90ce988600d5093aaef8ce8370f7a26a84"
)
HISTORICAL_DASHBOARD_SHA256 = (
    "0baa1ae7fd0644d4a4520a2a638087a7cc353455152dcfb7a59a6c2a59957309"
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PackageValidationError(message)


def assert_rubric_methodology(rubric: Mapping[str, Any]) -> None:
    """Require the corrected Ground Truth categories and scoring dimensions.

    Args:
        rubric (Mapping[str, Any]): Package ``rubric.json``.

    Raises:
        PackageValidationError: If a required category or dimension is missing.
    """
    categories = rubric.get("label_categories")
    _require(isinstance(categories, dict), "rubric.label_categories is required")
    for name in LABEL_CATEGORIES:
        _require(name in categories, f"rubric missing label category {name}")
        block = categories[name]
        _require(isinstance(block, dict), f"rubric category {name} must be an object")
        _require(bool(block.get("definition")), f"rubric category {name} needs a definition")
    dimensions = rubric.get("dimensions")
    _require(isinstance(dimensions, dict), "rubric.dimensions is required")
    for name in SCORING_DIMENSIONS:
        _require(name in dimensions, f"rubric missing scoring dimension {name}")
    methodology = rubric.get("methodology")
    _require(isinstance(methodology, dict), "rubric.methodology is required")
    _require(
        methodology.get("implementation_required_for_expected_impact") is False,
        "expected impact must not require an implemented feature",
    )
    _require(
        methodology.get("unknown_impacts_are_true_negatives") is False,
        "unknown impacts must not be scored as true negatives",
    )
    _require(
        methodology.get("excluded_cases_are_true_negatives") is False,
        "excluded cases must not be scored as true negatives",
    )
    _require(
        methodology.get("predictions_may_influence_ground_truth") is False,
        "predictions must not influence Ground Truth",
    )
    _require(
        methodology.get("historical_scores_may_influence_ground_truth") is False,
        "historical scores must not influence Ground Truth",
    )
    for name, label in IMPACT_LABELS.items():
        _require(categories[name].get("label") == label, f"rubric category {name} must be {label}")
    _require(
        categories["required_impact"].get("mandatory_recall_target") is True,
        "required impacts are mandatory recall targets",
    )
    _require(
        categories["possible_impact"].get("mandatory_recall_target") is False,
        "possible impacts must not be mandatory recall targets",
    )
    _require(
        methodology.get("revision_pairs_required_for_test_impact") is False,
        "expected test impacts must not require revision pairs",
    )
    _require(
        set(methodology.get("test_impact_policy") or {}) == set(IMPACT_LABELS.values()),
        "rubric must define the test impact policy",
    )
    modes = methodology.get("evaluation_modes") or []
    for mode in EVALUATION_MODES:
        _require(mode in modes, f"rubric missing evaluation mode {mode}")
    comparison = rubric.get("shared_retrieval_comparison") or {}
    _require(
        comparison.get("source_access") == "same ShopNova and ERPNext/Frappe trees",
        "shared retrieval comparisons must keep identical source access",
    )


def _label_version(case: Mapping[str, Any]) -> str:
    """Return a stable hash of the labeled impact entities.

    Args:
        case (Mapping[str, Any]): Ground Truth case.

    Returns:
        str: Sixteen-character label-version digest.
    """
    payload = {
        "possible": list((case.get("possible_impact") or {}).get("entities") or []),
        "required": list((case.get("required_impact") or {}).get("entities") or []),
        "supporting": list((case.get("supporting_evidence") or {}).get("entities") or []),
    }
    encoded = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def _entities(block: Any) -> list[str]:
    if isinstance(block, dict):
        return [str(item) for item in (block.get("entities") or [])]
    if isinstance(block, list):
        return [str(item) for item in block]
    return []


def assert_case_methodology(case: Mapping[str, Any]) -> None:
    """Validate one case against the finalized methodology.

    Args:
        case (Mapping[str, Any]): Ground Truth case.

    Raises:
        PackageValidationError: If the case labels violate the methodology.
    """
    case_id = case.get("case_id")
    _require(
        case.get("evaluation_mode") == "current_snapshot_analysis",
        f"{case_id} labels are current-snapshot analysis",
    )
    historical = case.get("historical_planning_time_evaluation") or {}
    _require(
        historical.get("status") == "blocked_missing_cutoff",
        f"{case_id} historical planning-time evaluation stays blocked without a cutoff",
    )
    seen: dict[str, str] = {}
    for name, label in IMPACT_LABELS.items():
        block = case.get(name)
        _require(isinstance(block, dict), f"{case_id} missing {name}")
        _require(block.get("label") == label, f"{case_id} {name} must be labeled {label}")
        rationale = block.get("rationale") or {}
        for entity in _entities(block):
            _require(entity not in seen, f"{case_id} {entity} in {seen.get(entity)} and {name}")
            seen[entity] = name
            _require(bool(rationale.get(entity)), f"{case_id} {entity} lacks rationale")
    for test in (case.get("test_coverage_review") or {}).get("reviewed_tests") or []:
        block_name = seen.get(test.get("test_id"))
        expected_label = IMPACT_LABELS[block_name] if block_name else "NOT_LABELED"
        _require(
            test.get("label") == expected_label,
            f"{case_id} test {test.get('test_id')} label mismatch",
        )
    for entity in _entities(case.get("unrelated_evidence")):
        _require(entity not in seen, f"{case_id} unrelated {entity} also in {seen.get(entity)}")
    required = case["required_impact"]
    for field, key in (
        ("files", "expected_impacted_source_files"),
        ("classes", "expected_classes"),
        ("functions", "expected_functions"),
        ("tests", "expected_impacted_tests"),
    ):
        _require(
            list(required.get(field) or []) == list(case.get(key) or []),
            f"{case_id} {key} must mirror required_impact.{field}",
        )
    inventory = set(case.get("candidate_function_inventory") or [])
    functions = set(required.get("functions") or []) | set(
        case["possible_impact"].get("functions") or []
    )
    _require(functions <= inventory, f"{case_id} labeled functions must be identifiable")
    _require(
        not inventory or set(case.get("expected_functions") or []) != inventory,
        f"{case_id} candidate inventory must not be copied into impacted labels",
    )
    observed = case.get("observed_changes") or {}
    _require(
        not (observed.get("entities") or []) and not (observed.get("revision_pairs") or []),
        f"{case_id} has no independently verified observed-change revision pairs",
    )
    edges = (case.get("verified_dependencies") or {}).get("edges")
    _require(isinstance(edges, list), f"{case_id} missing verified_dependencies")
    referenced = {ref.get("path") for ref in case.get("independent_source_references") or []}
    for edge in edges:
        _require(
            edge.get("relationship") not in NOT_A_DEPENDENCY_EDGE,
            "whitelisted method exposure is not a dependency edge",
        )
        _require(
            edge.get("source_file") in referenced and edge.get("target_file") in referenced,
            f"{case_id} dependency endpoint lacks a snapshot reference",
        )
        _require(bool(edge.get("source_token")), f"{case_id} dependency lacks source token")
    for entity in seen:
        if entity.startswith(("shopnova/", "erpnext/")):
            _require(
                entity.split(":", 1)[0] in referenced,
                f"{case_id} {entity} lacks a snapshot reference",
            )
    for path in case.get("verified_retrieval_files") or []:
        _require(
            str(path) in referenced,
            f"{case_id} verified retrieval file {path} lacks a snapshot reference",
        )
    provenance = case.get("label_provenance") or {}
    _require(provenance.get("predictions_used") is False, "predictions must not label GT")
    _require(
        provenance.get("previous_benchmark_scores_used") is False,
        "previous benchmark scores must not label GT",
    )
    _require(bool(case.get("previous_proposed_labels")), f"{case_id} missing previous labels")
    review = case.get("review_preparation") or {}
    _require(review.get("readiness") in REVIEW_READINESS, f"{case_id} invalid readiness")
    _require(isinstance(review.get("batch"), int), f"{case_id} missing review batch")
    _require(bool(review.get("corrections")), f"{case_id} missing correction rationale")
    _require(case.get("frozen") is False, f"{case_id} labels stay unfrozen")
    _require(case.get("reviewer_a") in ("", None), "do not fabricate reviewer A")
    _require(case.get("reviewer_b") in ("", None), "do not fabricate reviewer B")
    _require(case.get("reviewer_decision") in ("", None), f"{case_id} decision carried over")
    _require("owner_review" not in case, f"{case_id} owner review must move to audit history")
    current_version = _label_version(case)
    for entry in case.get("review_audit_history") or []:
        applies = entry.get("applies_to_current_labels")
        _require(applies in (True, False), f"{case_id} audit applicability is required")
        if applies is True:
            _require(
                entry.get("label_version") == current_version,
                f"{case_id} current-label decision must cite the current label version",
            )
        elif entry.get("label_version"):
            _require(
                entry.get("label_version") != current_version,
                f"{case_id} stale decision cannot share the current label version",
            )
    _require(
        case.get("class_function_status") == "proposed_pending_owner_review",
        f"{case_id} labels remain proposed pending owner review",
    )


def assert_pilot_case_methodology(case: Mapping[str, Any]) -> None:
    """Validate SHN-187 labels against the owner's corrections.

    Args:
        case (Mapping[str, Any]): SHN-187 Ground Truth case.

    Raises:
        PackageValidationError: If the SHN-187 labels violate the corrections.
    """
    _require(case.get("case_id") == PILOT_CASE_ID, "pilot case must be SHN-187")
    _require(case.get("applicability") == "APPLICABLE", "SHN-187 remains APPLICABLE")
    required = set(_entities(case.get("required_impact")))
    possible = set(_entities(case.get("possible_impact")))
    supporting = set(_entities(case.get("supporting_evidence")))
    unrelated = set(_entities(case.get("unrelated_evidence")))
    for path in ("shopnova/public/js/sre_list.js", "shopnova/api.py"):
        _require(path in required | possible, f"SHN-187 {path} is an impact target")
    _require(
        "shopnova/public/js/sre_list.js:onload" in possible,
        "SHN-187 onload stays possible unless its modification is necessary",
    )
    _require(
        "shopnova/public/js/sre_list.js:onload" not in required,
        "SHN-187 onload is not a mandatory recall target",
    )
    for entity in (
        "shopnova/public/js/sre_list.js:callback",
        "shopnova/api.py:reservation_counters",
        "shopnova/public/js/sre_list.js:item_code",
    ):
        _require(entity in required | possible, f"SHN-187 {entity} must be an impact")
    for path in (
        "shopnova/hooks.py",
        "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.py",
        "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.json",
    ):
        _require(path in supporting, f"SHN-187 supporting evidence missing {path}")
    _require(
        "shopnova/public/js/sre_list.js:ensure_delivered_column" in unrelated,
        "SHN-185 delivered-qty overlay must be unrelated unless coverage requires it",
    )
    _require(bool(case.get("expected_impacted_tests")), "SHN-187 linked tests are labeled")
    _require(
        "planning_cutoff_missing" in (case.get("missing_evidence") or []),
        "planning-time cutoff remains missing",
    )
    _require(bool(case.get("method_exposures")), "whitelist exposure must be recorded separately")
    history = [entry.get("decision") for entry in case.get("review_audit_history") or []]
    _require("NEEDS_EVIDENCE" in history, "previous owner decision remains in audit history")
    _require(
        history.count("APPROVE_WITH_CORRECTIONS") >= 2,
        "SHN-187 first-review correction remains in audit history",
    )


def assert_unknown_not_treated_as_negative(case: Mapping[str, Any]) -> None:
    """Reject unknown impacts recorded as unaffected true negatives.

    Args:
        case (Mapping[str, Any]): Ground Truth case.

    Raises:
        PackageValidationError: If unknown entities are listed as unaffected.
    """
    unknown = set(_entities(case.get("missing_evidence")))
    unknown_block = case.get("unknown_impacts")
    unknown.update(_entities(unknown_block))
    if isinstance(unknown_block, dict):
        _require(unknown_block.get("true_negative") is False, "unknown is not a true negative")
    unaffected = set(case.get("verified_unaffected_targets") or [])
    unaffected.update(case.get("verified_non_impacted_targets") or [])
    unaffected.update(_entities(case.get("unrelated_evidence")))
    _require(not unknown & unaffected, f"{case.get('case_id')} unknown impacts listed as unaffected")
    impacts = set(_entities(case.get("required_impact"))) | set(
        _entities(case.get("possible_impact"))
    )
    _require(not impacts & unaffected, f"{case.get('case_id')} impact listed as unaffected")
    _require(not impacts & unknown, f"{case.get('case_id')} impact listed as unknown")
    if case.get("applicability") == NOT_APPLICABLE_STATUS:
        _require(not impacts, f"{case.get('case_id')} NOT_APPLICABLE has impacts")
    role = case.get("case_role")
    if role is not None or case.get("acceptance_scoring_included") is False:
        case_id = case.get("case_id")
        _require(role in EXCLUDED_CASE_ROLES, f"{case_id} invalid excluded case role")
        _require(
            case.get("acceptance_scoring_included") is False,
            f"{case_id} {role} cases are excluded from acceptance scoring",
        )
        _require(
            case.get("applicability") != NOT_APPLICABLE_STATUS,
            f"{case_id} excluded cases are not NOT_APPLICABLE negatives",
        )
        _require(
            "impact" in ((unknown_block or {}).get("scopes") or []),
            f"{case_id} excluded cases must leave impact unknown",
        )
        if role == TEST_EVIDENCE_ROLE:
            _require(not impacts, f"{case_id} test evidence is not a change request")
            _require(bool(case.get("test_evidence_for")), f"{case_id} missing tested case")
    if case.get("applicability") == UNCONFIRMED_APPLICABILITY_VALUE:
        _require(
            case.get("applicability_status") == UNCONFIRMED_APPLICABILITY,
            f"{case.get('case_id')} UNCONFIRMED applicability needs unconfirmed status",
        )
    if case.get("applicability_status") == UNCONFIRMED_APPLICABILITY:
        _require(
            not unaffected,
            f"{case.get('case_id')} unconfirmed applicability cannot verify unaffected targets",
        )
        scopes = (unknown_block or {}).get("scopes") or []
        _require(
            "impact" in scopes,
            f"{case.get('case_id')} unconfirmed applicability must leave impact unknown",
        )


def assert_review_batches(cases: list[Mapping[str, Any]], worksheet: Path) -> None:
    """Require review batches of five with reviewed cases pinned and the rest ordered by readiness.

    Args:
        cases (list[Mapping[str, Any]]): All Ground Truth cases.
        worksheet (Path): Consolidated review worksheet.

    Raises:
        PackageValidationError: If batching or worksheet coverage is wrong.
    """
    _require(len(cases) == 30, "package must keep 30 cases")
    with worksheet.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    by_id = {case["case_id"]: case["review_preparation"] for case in cases}
    _require(sorted(row["case_id"] for row in rows) == sorted(by_id), "worksheet case mismatch")
    reviewed_count = len(REVIEWED_CASE_ORDER)
    remaining = []
    for index, row in enumerate(rows):
        review = by_id[row["case_id"]]
        _require(review["batch"] == index // REVIEW_BATCH_SIZE + 1, "worksheet batch mismatch")
        _require(row["review_batch"] == str(review["batch"]), "worksheet batch column mismatch")
        _require(row["review_readiness"] == review["readiness"], "worksheet readiness mismatch")
        rank = REVIEW_READINESS.index(review["readiness"])
        if index >= reviewed_count:
            remaining.append(rank)
    _require(
        tuple(row["case_id"] for row in rows[:reviewed_count]) == REVIEWED_CASE_ORDER,
        "reviewed batches remain in their original order",
    )
    _require(remaining == sorted(remaining), "later review batches must prioritize ready cases")


def assert_evidence_checklist(ground_truth: Mapping[str, Any]) -> None:
    """Require one checklist covering missing snapshot data sources.

    Args:
        ground_truth (Mapping[str, Any]): Code-dependencies Ground Truth document.

    Raises:
        PackageValidationError: If the checklist is missing or incomplete.
    """
    checklist = ground_truth.get("evidence_checklist")
    _require(isinstance(checklist, dict), "evidence checklist is required")
    _require(bool(checklist.get("note")), "evidence checklist needs a note")
    items = checklist.get("items")
    _require(isinstance(items, list) and items, "evidence checklist items are required")
    by_id = {case["case_id"]: case for case in ground_truth.get("cases") or []}
    covered: dict[str, set[str]] = {}
    seen_ids: set[str] = set()
    for item in items:
        _require(isinstance(item, dict), "evidence checklist item must be an object")
        item_id = str(item.get("id") or "")
        token = str(item.get("missing_evidence") or "")
        cases = [str(case_id) for case_id in (item.get("cases") or [])]
        _require(item_id and item_id not in seen_ids, "evidence checklist ids must be unique")
        seen_ids.add(item_id)
        _require(bool(token), f"evidence checklist {item_id} needs missing_evidence")
        _require(bool(item.get("needed")), f"evidence checklist {item_id} needs a needed field")
        _require(item.get("status") == "open", f"evidence checklist {item_id} stays open")
        _require(bool(cases), f"evidence checklist {item_id} needs cases")
        covered[token] = set(cases)
        for case_id in cases:
            _require(case_id in by_id, f"evidence checklist {item_id} unknown case {case_id}")
            missing = set(by_id[case_id].get("missing_evidence") or [])
            _require(
                token in missing,
                f"{case_id} must cite checklist token {token}",
            )
    snapshot_tokens: dict[str, set[str]] = {}
    for case in by_id.values():
        for token in case.get("missing_evidence") or []:
            if str(token).endswith("_not_in_snapshot"):
                snapshot_tokens.setdefault(str(token), set()).add(str(case["case_id"]))
    _require(
        snapshot_tokens == covered,
        "evidence checklist must cover every missing snapshot data source once",
    )


def assert_historical_scores_preserved(eval_root: Path) -> None:
    """Refuse silent overwrite or rescoring of historical #733 artifacts.

    Args:
        eval_root (Path): ``data/eval`` root.

    Raises:
        PackageValidationError: If a pinned historical hash changed.
    """
    score = (
        eval_root
        / "spikes"
        / "734"
        / "deliverables"
        / "733"
        / "rca"
        / "graphify"
        / "graphify_standalone_after_score.json"
    )
    dashboard = (
        eval_root
        / "spikes"
        / "734"
        / "deliverables"
        / "733"
        / "history"
        / "previous_runs"
        / "733-t177u-prearchive-20261229T161951Z"
        / "comparative_dashboard.html"
    )
    score_hash = hashlib.sha256(score.read_bytes()).hexdigest()
    dashboard_hash = hashlib.sha256(dashboard.read_bytes()).hexdigest()
    _require(score_hash == HISTORICAL_SCORE_SHA256, "historical Graphify scores changed")
    _require(
        dashboard_hash == HISTORICAL_DASHBOARD_SHA256,
        "historical comparative dashboard changed",
    )


def assert_code_dependency_methodology(eval_root: Path, package_dir: Path) -> None:
    """Run methodology checks for the code-dependencies package.

    Args:
        eval_root (Path): ``data/eval`` root.
        package_dir (Path): ``benchmarks/code_dependencies``.

    Raises:
        PackageValidationError: If rubric, labels, or historical pins fail.
    """
    rubric = load_json(package_dir / "rubric.json")
    ground_truth = load_json(package_dir / "ground_truth.json")
    assert_rubric_methodology(rubric)
    cases = list(ground_truth.get("cases") or [])
    for case in cases:
        assert_case_methodology(case)
        assert_unknown_not_treated_as_negative(case)
    pilot = next(case for case in cases if case.get("case_id") == PILOT_CASE_ID)
    assert_pilot_case_methodology(pilot)
    assert_review_batches(cases, package_dir / "review_worksheet.csv")
    assert_evidence_checklist(ground_truth)
    assert_historical_scores_preserved(eval_root)
    _require(ground_truth.get("frozen") is False, "Ground Truth stays unfrozen")
    _require(ground_truth.get("approval_status") == "draft", "Ground Truth stays draft")
    _require(ground_truth.get("dual_reviewed") is False, "dual review was not fabricated")
