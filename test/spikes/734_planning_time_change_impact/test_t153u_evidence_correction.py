"""t153u evaluation-only code-dependency evidence and citation grounding."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from contracts.cases import ALLOWED_IMPACT_KINDS
from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    EvidenceIndexEntry,
    validate_citations_for_impact,
)
from contracts.predictions import PredictedImpact
from poc.code_dependency_evidence import (
    EVAL_CODE_DEPENDENCY_KIND,
    validate_eval_code_dependency_contract,
)
from poc.eval_citation_grounding import (
    EVAL_CONTRACT_ID,
    EvalPredictedClaim,
    diagnose_eval_claim,
    index_verified_code_evidence,
    validate_eval_claim_citations,
)
from poc.evaluation_layers import (
    score_l2_code_dependency_retrieval,
    score_l3_planning_time_downstream,
    separate_layer_report,
)
from poc.relationship_registry import canonicalize_relationship, relationship_supported
from poc.source_evidence_verification import verify_relationship_against_source
from poc.t153u_review_readiness import (
    EVAL_PROJECT_ID,
    EVAL_WORKSPACE_ID,
    evidence_record_from_dependency,
)
from shared.schemas.predictions import PredictionContractError, validate_prediction
from shared.validation.packages import assert_prediction_cases_have_no_labels, load_json
from shared.validation.prediction_schema import GOLD_LABEL_KEYS

REPO = Path(__file__).resolve().parents[3]
EVAL_ROOT = REPO / "data" / "eval"
OUT = EVAL_ROOT / "spikes" / "734" / "deliverables" / "733"
CUTOFF = "2026-12-26T00:00:00Z"
REVISION_AT = "2026-12-25T00:00:00Z"
AFTER_CUTOFF = "2026-12-27T00:00:00Z"
CODE_TARGET = "shopnova/hooks.py->shopnova/public/js/sre_list.js"


def _shn187_hooks_record() -> dict:
    ground_truth = load_json(
        EVAL_ROOT / "benchmarks" / "code_dependencies" / "ground_truth.json"
    )
    case = next(item for item in ground_truth["cases"] if item["case_id"] == "SHN-187")
    dep = next(
        item
        for item in case["direct_dependencies"]
        if item["source_file"] == "shopnova/hooks.py"
        and item["target_file"] == "shopnova/public/js/sre_list.js"
    )
    return evidence_record_from_dependency(
        dep,
        revisions=case["repository_revisions"],
        case_id="SHN-187",
    )


def _empty_context() -> CitationContext:
    return CitationContext(
        workspace_id=EVAL_WORKSPACE_ID,
        project_id=EVAL_PROJECT_ID,
        evidence_cutoff_at=CUTOFF,
        authorized_artifact_ids=frozenset(),
        index={},
    )


def _indexed_code_context(
    record: dict | None = None,
    *,
    revision_at: str = REVISION_AT,
) -> tuple[CitationContext, dict]:
    payload = dict(record or _shn187_hooks_record())
    context = index_verified_code_evidence(
        _empty_context(),
        [payload],
        revision_at=revision_at,
        require_source_verification=True,
    )
    return context, payload


def test_relationship_registry_keeps_frappe_names_as_extensions() -> None:
    assert relationship_supported("imports")
    assert relationship_supported("doctype_list_js")
    assert canonicalize_relationship("doctype_list_js") == "registers_hook"
    assert canonicalize_relationship("js_to_python_api") == "invokes_api"
    assert canonicalize_relationship("cross_repository_document_binding") == (
        "cross_repository_dependency"
    )
    assert canonicalize_relationship("registers") == "registers_hook"
    assert canonicalize_relationship("contains") == "contains"


def test_eval_contract_requires_t153u_fields() -> None:
    record = _shn187_hooks_record()
    assert validate_eval_code_dependency_contract(record)["ok"] is True
    incomplete = dict(record)
    incomplete["evidence_cutoff"] = ""
    assert validate_eval_code_dependency_contract(incomplete)["ok"] is False


def test_valid_code_dependency_evidence_supports_a_code_claim() -> None:
    context, record = _indexed_code_context()
    claim = EvalPredictedClaim(
        kind=EVAL_CODE_DEPENDENCY_KIND,
        target_id=CODE_TARGET,
        evidence_refs=(record["evidence_reference"],),
    )
    validate_eval_claim_citations(claim, context=context)
    diagnosis = diagnose_eval_claim(claim, context=context)
    assert diagnosis["valid"] is True
    assert diagnosis["rejection_class"] == "accepted"


def test_unverified_relationship_fails_closed() -> None:
    record = _shn187_hooks_record()
    record["source_line_start"] = 1
    record["source_line_end"] = 1
    verification = verify_relationship_against_source(record)
    assert verification["confirmed"] is False
    assert verification["graphify_report_alone"] is False
    context = index_verified_code_evidence(
        _empty_context(),
        [record],
        revision_at=REVISION_AT,
        require_source_verification=True,
    )
    claim = EvalPredictedClaim(
        kind=EVAL_CODE_DEPENDENCY_KIND,
        target_id=CODE_TARGET,
        evidence_refs=(record["evidence_reference"],),
    )
    diagnosis = diagnose_eval_claim(claim, context=context)
    assert diagnosis["valid"] is False
    assert diagnosis["rejection_class"] == "invalid_citation_identifier"


def test_unauthorized_source_reference_fails_closed() -> None:
    record = _shn187_hooks_record()
    record["workspace_id"] = "other-workspace"
    context = index_verified_code_evidence(
        _empty_context(),
        [record],
        revision_at=REVISION_AT,
        require_source_verification=True,
    )
    assert record["evidence_reference"] not in context.index

    context, record = _indexed_code_context()
    unauthorized = CitationContext(
        workspace_id=EVAL_WORKSPACE_ID,
        project_id=EVAL_PROJECT_ID,
        evidence_cutoff_at=CUTOFF,
        authorized_artifact_ids=frozenset(),
        index=context.index,
    )
    diagnosis = diagnose_eval_claim(
        EvalPredictedClaim(
            kind=EVAL_CODE_DEPENDENCY_KIND,
            target_id=CODE_TARGET,
            evidence_refs=(record["evidence_reference"],),
        ),
        context=unauthorized,
    )
    assert diagnosis["valid"] is False
    assert diagnosis["rejection_class"] == "unauthorized_source_reference"


def test_evidence_after_cutoff_is_rejected() -> None:
    context, record = _indexed_code_context(revision_at=AFTER_CUTOFF)
    diagnosis = diagnose_eval_claim(
        EvalPredictedClaim(
            kind=EVAL_CODE_DEPENDENCY_KIND,
            target_id=CODE_TARGET,
            evidence_refs=(record["evidence_reference"],),
        ),
        context=context,
    )
    assert diagnosis["valid"] is False
    assert diagnosis["rejection_class"] == "evidence_after_cutoff"


def test_self_citations_remain_rejected() -> None:
    context, record = _indexed_code_context()
    evidence_id = record["evidence_reference"]
    self_context = CitationContext(
        workspace_id=context.workspace_id,
        project_id=context.project_id,
        evidence_cutoff_at=context.evidence_cutoff_at,
        authorized_artifact_ids=context.authorized_artifact_ids,
        index={
            evidence_id: EvidenceIndexEntry(
                artifact_id=evidence_id,
                workspace_id=context.workspace_id,
                project_id=context.project_id,
                revision_at=REVISION_AT,
                content=context.index[evidence_id].content,
                supports_targets=frozenset({evidence_id}),
                supports_kinds=frozenset({EVAL_CODE_DEPENDENCY_KIND}),
            )
        },
    )
    diagnosis = diagnose_eval_claim(
        EvalPredictedClaim(
            kind=EVAL_CODE_DEPENDENCY_KIND,
            target_id=evidence_id,
            evidence_refs=(evidence_id,),
        ),
        context=self_context,
    )
    assert diagnosis["valid"] is False
    assert diagnosis["rejection_class"] == "self_citation"


def test_code_evidence_cannot_independently_validate_jira_or_test_claims() -> None:
    context, record = _indexed_code_context()
    for kind, target in (
        ("work_item", "SHN-187"),
        ("requirement", "REQ-187"),
        ("test", "tests/test_sre.py"),
    ):
        diagnosis = diagnose_eval_claim(
            EvalPredictedClaim(
                kind=kind,
                target_id=target,
                evidence_refs=(record["evidence_reference"],),
            ),
            context=context,
        )
        assert diagnosis["valid"] is False
        assert diagnosis["rejection_class"] == "unsupported_impact_claim"
        assert "cannot independently validate" in str(diagnosis["error"])


def test_verified_cross_source_traceability_supports_downstream_claims() -> None:
    context, record = _indexed_code_context()
    jira_id = "jira:SHN-187"
    jira_entry = EvidenceIndexEntry(
        artifact_id=jira_id,
        workspace_id=EVAL_WORKSPACE_ID,
        project_id=EVAL_PROJECT_ID,
        revision_at=REVISION_AT,
        content="independent Jira traceability",
        supports_targets=frozenset({"SHN-187"}),
        supports_kinds=frozenset({"work_item"}),
    )
    mixed = CitationContext(
        workspace_id=context.workspace_id,
        project_id=context.project_id,
        evidence_cutoff_at=context.evidence_cutoff_at,
        authorized_artifact_ids=frozenset(set(context.authorized_artifact_ids) | {jira_id}),
        index={**context.index, jira_id: jira_entry},
    )
    validate_eval_claim_citations(
        EvalPredictedClaim(
            kind="cross_source",
            target_id="SHN-187",
            evidence_refs=(record["evidence_reference"], jira_id),
        ),
        context=mixed,
    )
    rejected = diagnose_eval_claim(
        EvalPredictedClaim(
            kind="cross_source",
            target_id="SHN-187",
            evidence_refs=(record["evidence_reference"],),
        ),
        context=context,
    )
    assert rejected["valid"] is False
    assert rejected["rejection_class"] == "missing_cross_source_relationship"


def test_production_contract_still_rejects_code_dependency_impacts() -> None:
    assert EVAL_CODE_DEPENDENCY_KIND not in ALLOWED_IMPACT_KINDS
    with pytest.raises(PredictionContractError):
        validate_prediction(
            {
                "case_id": "SHN-187",
                "config": "C",
                "adapter_version": "eval",
                "pins": {"config": "C"},
                "impacts": [
                    {
                        "kind": EVAL_CODE_DEPENDENCY_KIND,
                        "target_id": CODE_TARGET,
                        "evidence_refs": ["code:SHN-187"],
                    }
                ],
                "abstained_dimensions": [],
                "unsupported_dimensions": [],
                "no_impact": False,
                "product_gaps": [],
            }
        )


def test_production_citation_validation_still_fail_closes_on_empty_graphify_supports() -> None:
    graphify_id = "graphify:shopnova:hooks.py:L13"
    context = CitationContext(
        workspace_id=EVAL_WORKSPACE_ID,
        project_id=EVAL_PROJECT_ID,
        evidence_cutoff_at=CUTOFF,
        authorized_artifact_ids=frozenset({graphify_id}),
        index={
            graphify_id: EvidenceIndexEntry(
                artifact_id=graphify_id,
                workspace_id=EVAL_WORKSPACE_ID,
                project_id=EVAL_PROJECT_ID,
                revision_at=REVISION_AT,
                content="graphify hit",
                supports_targets=frozenset(),
                supports_kinds=frozenset(),
            )
        },
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(
            PredictedImpact(
                kind="work_item",
                target_id="SHN-187",
                evidence_refs=(graphify_id,),
                confidence=0.4,
            ),
            context=context,
        )


def test_config_c_and_h2_do_not_use_residual_rag() -> None:
    config_c = json.loads((OUT / "runs" / "exploratory" / "C.json").read_text(encoding="utf-8"))
    case = next(item for item in config_c["cases"] if item["case_id"] == "SHN-187")
    assert case["rag_fallback_used"] is False
    assert case["residual_rag"] is False
    assert case["no_assemble_rag"] is True
    assert case["graphify_hit_count"] > 0
    assert case["impact_count"] == 0
    config_h2 = json.loads((OUT / "runs" / "exploratory" / "H2.json").read_text(encoding="utf-8"))
    h2_case = next(item for item in config_h2["cases"] if item["case_id"] == "SHN-187")
    assert h2_case["impact_count"] == 0
    assert h2_case.get("rag_fallback_used") in (None, False)


def _json_keys(value: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for name, child in value.items():
            keys.add(str(name))
            keys.update(_json_keys(child))
    elif isinstance(value, list):
        for child in value:
            keys.update(_json_keys(child))
    return keys


def test_ground_truth_cannot_leak_into_prediction_inputs() -> None:
    cases_path = EVAL_ROOT / "benchmarks" / "code_dependencies" / "cases.json"
    payload = load_json(cases_path)
    assert_prediction_cases_have_no_labels(cases_path.parent)
    keys = _json_keys(payload)
    assert GOLD_LABEL_KEYS.isdisjoint(keys)
    assert "expected_impacted_source_files" not in keys
    assert "expected_classes" not in keys


def test_l2_is_not_penalized_for_missing_l3_and_incomplete_labels_are_not_fp_fn() -> None:
    l2 = score_l2_code_dependency_retrieval(
        predicted_files=["shopnova/hooks.py"],
        expected_files=["shopnova/hooks.py", "shopnova/api.py"],
        incomplete_labels=True,
    )
    l3 = score_l3_planning_time_downstream(
        missing_evidence=["planning_snapshot_not_recoverable"]
    )
    report = separate_layer_report(l2=l2, l3=l3)
    assert l2["l3_penalized"] is False
    assert l2["false_positives_scored"] is False
    assert l2["false_negatives_scored"] is False
    assert l3["status"] == "blocked_missing_evidence"
    assert report["do_not_penalize_l2_for_missing_l3"] is True
    assert report["l2_success_is_not_l3_capability"] is True


def test_acceptance_gates_remain_enforced() -> None:
    packages = [
        "code_dependencies",
        "change_impact",
        "api_contract",
        "api_downstream_impact",
    ]
    for name in packages:
        manifest = load_json(EVAL_ROOT / "benchmarks" / name / "manifest.json")
        assert manifest.get("frozen") in (None, False)
        assert manifest.get("dual_reviewed") in (None, False)
    change_impact = load_json(EVAL_ROOT / "benchmarks" / "change_impact" / "ground_truth.json")
    assert all(
        item["review_status"] == "blocked_missing_evidence"
        for item in change_impact["cases"]
    )
    downstream = load_json(
        EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "ground_truth.json"
    )
    assert all(item["downstream_impact"] == "UNKNOWN" for item in downstream["cases"])
    assert all(item["claimed_downstream_impact"] is False for item in downstream["cases"])
    code_deps = load_json(EVAL_ROOT / "benchmarks" / "code_dependencies" / "ground_truth.json")
    assert code_deps["frozen"] is False
    assert code_deps["dual_reviewed"] is False
    assert all(item.get("reviewer_a") in ("", None) for item in code_deps["cases"])
    assert all(item.get("reviewer_b") in ("", None) for item in code_deps["cases"])


def test_wrong_evaluation_contract_fails_closed() -> None:
    context, record = _indexed_code_context()
    diagnosis = diagnose_eval_claim(
        EvalPredictedClaim(
            kind=EVAL_CODE_DEPENDENCY_KIND,
            target_id=CODE_TARGET,
            evidence_refs=(record["evidence_reference"],),
            evaluation_contract="kernector.production.citation.v1",
        ),
        context=context,
    )
    assert diagnosis["valid"] is False
    assert diagnosis["rejection_class"] == "unsupported_evidence_type"
    assert EVAL_CONTRACT_ID != "kernector.production.citation.v1"
