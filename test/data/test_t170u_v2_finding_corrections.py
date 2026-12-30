"""t170u prospective v2 finding corrections for #733."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename
from shared.validation.packages import load_json, validate_package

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
DASHBOARD_SHA256 = (
    "0baa1ae7fd0644d4a4520a2a638087a7cc353455152dcfb7a59a6c2a59957309"
)
OPENAPI_8FC7_SHA256 = (
    "76b4a3abea0243dc93aecdcb501415d4464b2ef9a55e09748a2b32cc7bc4f8fd"
)

UNCHANGED_BEHAVIOR_IDS = (
    "PROS-004",
    "PROS-015",
    "PROS-024",
    "PROS-028",
    "PROS-030",
)
KEEP_OR_UNCHANGED_EMPTY_IMPACT = UNCHANGED_BEHAVIOR_IDS + ("PROS-017",)
IDENTIFIER_TOKENS = (
    "item_name",
    "SKU-NOVA-BLANK",
    "reserved_qty",
    "delivered_qty",
    "voucher_no",
    "warehouse_summary",
    "item_group",
    "data-key",
    "not_found",
    "fill_rate_pct",
    "seed_phase3",
    "page_title",
    "enable_stock_reservation",
    "reservation_counters",
    "--sn-brand",
)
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


def _paths(records: list[dict[str, object]]) -> set[str]:
    """Collect path values from labeled evidence rows.

    Args:
        records (list[dict[str, object]]): Impact or evidence rows.

    Returns:
        set[str]: Unique file paths.
    """
    return {str(item["path"]) for item in records}


def test_historical_bytes_stay_pinned() -> None:
    """Historical packages and the canonical dashboard stay byte-identical."""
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
    assert _sha256(dashboard) == DASHBOARD_SHA256
    historical_results = EVAL_ROOT / "spikes" / "734" / "deliverables" / "733" / "results"
    assert historical_results.is_dir()


def test_unchanged_behavior_is_not_required_impact() -> None:
    """Keep, preserve, and already-satisfied requirements stay supporting."""
    labels = {
        item["case_id"]: item
        for item in load_json(
            EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json"
        )["cases"]
    }
    for case_id in UNCHANGED_BEHAVIOR_IDS:
        row = labels[case_id]
        assert row["expected_impacts"] == []
        assert row["supporting_evidence"]
        assert row["status"] == "draft"
        assert row["approval_status"] == "draft"
        assert row["dual_reviewed"] is False
    assert _paths(labels["PROS-015"]["supporting_evidence"]) >= {
        "shopnova/scripts/seed_phase2.py",
        "shopnova/public/js/sre_list.js",
    }
    assert _paths(labels["PROS-024"]["supporting_evidence"]) >= {
        "shopnova/scripts/ensure_erpnext_masters.py",
        "shopnova/scripts/seed_phase2.py",
    }
    assert "erpnext/stock/doctype/stock_reservation_entry/test_stock_reservation_entry.py" in labels[
        "PROS-024"
    ]["expected_tests"]
    assert _paths(labels["PROS-028"]["supporting_evidence"]) >= {
        "shopnova/shopnova/doctype/sn_stock_transfer_config/sn_stock_transfer_config.py",
        "frappe/model/document.py",
    }
    assert "frappe/tests/test_document.py" in labels["PROS-028"]["expected_tests"]
    assert _paths(labels["PROS-030"]["supporting_evidence"]) >= {"shopnova/api.py"}


def test_pros017_distinguishes_test_changes_from_production_impacts() -> None:
    """Assertion coverage is a test change; existing production selectors stay supporting."""
    row = next(
        item
        for item in load_json(
            EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json"
        )["cases"]
        if item["case_id"] == "PROS-017"
    )
    assert row["expected_impacts"] == []
    assert "shopnova/public/js/sre_list.js" in _paths(row["supporting_evidence"])
    assert "shopnova_unit_tests" in row["missing_evidence"]
    assert row["expected_tests"] == []
    possible = _paths(row["possible_impacts"])
    assert "playwright/capture_phase2.py" in possible
    assert "shopnova/public/js/sre_list.js" not in possible


def test_supporting_schema_is_not_required_impact() -> None:
    """Existing doctype fields and CSS registration stay supporting evidence."""
    labels = {
        item["case_id"]: item
        for item in load_json(
            EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json"
        )["cases"]
    }
    assert _paths(labels["PROS-009"]["expected_impacts"]) == {
        "shopnova/public/js/ops_dashboard.js"
    }
    assert "shopnova/shopnova/doctype/sn_ops_dashboard/sn_ops_dashboard.json" in _paths(
        labels["PROS-009"]["supporting_evidence"]
    )
    assert _paths(labels["PROS-016"]["expected_impacts"]) == {
        "shopnova/public/js/ops_dashboard.js"
    }
    assert {
        "shopnova/shopnova/doctype/sn_ops_dashboard/sn_ops_dashboard.json",
        "shopnova/shopnova/doctype/sn_ops_metric_row/sn_ops_metric_row.json",
    } <= _paths(labels["PROS-016"]["supporting_evidence"])
    assert _paths(labels["PROS-027"]["expected_impacts"]) == {
        "shopnova/public/css/shopnova.css"
    }
    assert "shopnova/hooks.py" in _paths(labels["PROS-027"]["supporting_evidence"])


def test_pros004_and_pros019_complete_source_references() -> None:
    """Missing native list and transfer-config citations are present and hashed."""
    hashes = _snapshot_hashes()
    labels = {
        item["case_id"]: item
        for item in load_json(
            EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json"
        )["cases"]
    }
    evidence_004 = {
        (item["path"], item["line"], item["symbol"])
        for item in labels["PROS-004"]["source_evidence"]
    }
    assert (
        "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.json",
        485,
        "title_field",
    ) in evidence_004
    assert (
        "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry_list.js",
        4,
        "listview_settings",
    ) in evidence_004
    assert (
        "frappe/public/js/frappe/list/list_view.js",
        700,
        "title_field first column",
    ) in evidence_004
    assert (
        "frappe/model/meta.py",
        368,
        "title_field list fields",
    ) in evidence_004
    assert labels["PROS-004"]["expected_impacts"] == []
    evidence_019 = {
        (item["path"], item["line"], item["symbol"])
        for item in labels["PROS-019"]["source_evidence"]
    }
    assert (
        "shopnova/shopnova/doctype/sn_stock_transfer_config/sn_stock_transfer_config.json",
        74,
        "transfer_rules",
    ) in evidence_019
    assert (
        "shopnova/scripts/seed_phase2.py",
        462,
        "priority",
    ) in evidence_019
    assert "shopnova/scripts/seed_phase3.py" not in {
        item["path"] for item in labels["PROS-019"]["possible_impacts"]
    }
    assert "shopnova/scripts/seed_phase2.py" in {
        item["path"] for item in labels["PROS-019"]["possible_impacts"]
    }
    for case_id in ("PROS-004", "PROS-019"):
        for evidence in labels[case_id]["source_evidence"]:
            assert evidence["sha256"] == hashes[evidence["dataset"]][evidence["path"]]
            assert "/Users/" not in evidence["path"]


def test_prediction_queries_omit_gold_identifiers() -> None:
    """Retrieval inputs use requirement language without unique field or SKU tokens."""
    cases = load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "cases.json")
    requirements = load_json(
        EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "requirements.json"
    )
    by_id = {item["case_id"]: item["query"] for item in requirements["cases"]}
    for item in cases["cases"]:
        query = item["query"]
        assert query == by_id[item["case_id"]]
        lowered = query.lower()
        for token in IDENTIFIER_TOKENS:
            assert token.lower() not in lowered
        assert "expected_impacts" not in item
        assert item["query_ref"].startswith(
            "benchmarks/code_dependencies/v2/requirements.json#"
        )


def test_remove_completion_model_required_is_request_compatible() -> None:
    """Dropping a required list while keeping model is non-breaking for existing clients."""
    baseline_path = (
        EVAL_ROOT
        / "datasets"
        / "openapi"
        / "v2"
        / "specs"
        / "openai_8fc7f83b17d2c10bc2025ad503b5de55319e8d6b.yaml"
    )
    candidate_path = (
        EVAL_ROOT
        / "datasets"
        / "openapi"
        / "v2"
        / "controlled"
        / "ctrl-openai-8fc7-remove-completion-model-required.yaml"
    )
    assert _sha256(baseline_path) == OPENAPI_8FC7_SHA256
    baseline, _url = read_from_filename(str(baseline_path))
    candidate, _url = read_from_filename(str(candidate_path))
    validate(baseline)
    validate(candidate)
    base_schema = baseline["components"]["schemas"]["CreateCompletionRequest"]
    cand_schema = candidate["components"]["schemas"]["CreateCompletionRequest"]
    assert base_schema["required"] == ["model"]
    assert "required" not in cand_schema
    assert "model" in cand_schema["properties"]
    assert set(baseline["paths"]) == set(candidate["paths"])
    labels = {
        item["case_id"]: item
        for item in load_json(
            EVAL_ROOT / "benchmarks" / "api_contract" / "v2" / "ground_truth.json"
        )["controlled_pairs"]
    }
    row = labels["ctrl-openai-8fc7-remove-completion-model-required"]
    assert row["expected_breaking"] is False
    assert row["status"] == "draft"
    assert "oasdiff was not used" in row["label_source"]
    findings = " ".join(row["independent_findings"]).lower()
    assert "optional" in findings or "non-breaking" in findings
    assert set(labels) == set(CONTROLLED_BREAKING + CONTROLLED_NON_BREAKING)
    for case_id in CONTROLLED_BREAKING:
        assert labels[case_id]["expected_breaking"] is True
    for case_id in CONTROLLED_NON_BREAKING:
        assert labels[case_id]["expected_breaking"] is False


def test_all_source_references_and_openapi_hashes_match() -> None:
    """Every remaining source citation and OpenAPI pair hash matches stored bytes."""
    hashes = _snapshot_hashes()
    labels = load_json(
        EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json"
    )
    cited = set()
    for item in labels["cases"]:
        assert item["source_evidence"]
        for evidence in item["source_evidence"]:
            dataset = evidence["dataset"]
            path = evidence["path"]
            assert evidence["sha256"] == hashes[dataset][path]
            cited.add(dataset)
            assert "/Users/" not in path
    assert cited == {"shopnova", "erpnext", "frappe"}
    cases = load_json(EVAL_ROOT / "benchmarks" / "api_contract" / "v2" / "cases.json")
    for record in cases["historical_pairs"] + cases["controlled_pairs"]:
        for kind in ("baseline", "candidate"):
            spec = EVAL_ROOT / record[f"{kind}_spec"]
            assert spec.is_file()
            assert _sha256(spec) == record[f"{kind}_sha256"]
    validate_package(EVAL_ROOT, "code_dependencies/v2")
    validate_package(EVAL_ROOT, "api_contract/v2")


def test_review_docs_record_corrected_draft_counts() -> None:
    """Readiness docs stay draft and record the corrected controlled split."""
    review = (EVAL_ROOT / "HUMAN_REVIEW.md").read_text(encoding="utf-8")
    raw = (EVAL_ROOT / "HUMAN_REVIEW.csv").read_bytes()
    assert b"\r\n" in raw
    with (EVAL_ROOT / "HUMAN_REVIEW.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    controlled = [row for row in rows[1:] if row[0] == "api_contract.v2.controlled"]
    by_id = {row[1]: row for row in controlled}
    assert by_id["ctrl-openai-8fc7-remove-completion-model-required"][15] == "non_breaking"
    assert all(row[3] == "draft" for row in controlled)
    assert all(row[4] == "false" for row in controlled)
    assert all(row[19] == "" for row in controlled)
    assert "3 breaking / 5 non-breaking" in review
    assert "eligible freeze count is 0" in review.lower()
    payload = json.dumps(
        load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json")
    )
    assert "/Users/" not in payload
    assert "private/shopnova" not in payload
