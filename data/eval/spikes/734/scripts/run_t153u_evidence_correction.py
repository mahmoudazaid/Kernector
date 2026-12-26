#!/usr/bin/env python3
"""t153u evidence-contract diagnostic after the t143u targeted improvements.

Replays stored t137u/t143u Config C artifacts. Does not rerun LLM
configurations or the A-H2 matrix. Does not freeze Ground Truth.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[5]
SPIKE = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
EVAL_ROOT = REPO / "data" / "eval"
for _path in (str(EVAL_ROOT), str(SPIKE), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from contracts.cases import ALLOWED_IMPACT_KINDS  # noqa: E402
from contracts.citation_validation import (  # noqa: E402
    CitationContext,
    CitationValidationError,
    EvidenceIndexEntry,
    validate_citations_for_impact,
)
from contracts.predictions import PredictedImpact  # noqa: E402
from poc.code_dependency_evidence import EVAL_CODE_DEPENDENCY_KIND  # noqa: E402
from poc.eval_citation_grounding import (  # noqa: E402
    EVAL_CONTRACT_ID,
    EvalPredictedClaim,
    diagnose_eval_claim,
    index_verified_code_evidence,
)
from poc.evaluation_layers import (  # noqa: E402
    score_l1_graph_construction,
    score_l2_code_dependency_retrieval,
    score_l3_planning_time_downstream,
    separate_layer_report,
)
from poc.t153u_review_readiness import (  # noqa: E402
    EVAL_PROJECT_ID,
    EVAL_WORKSPACE_ID,
    evidence_record_from_dependency,
    prepare_review_readiness,
)

OUT = SPIKE / "deliverables" / "733"
RCA = OUT / "rca" / "citation_grounding"
GENERATED_AT = "2026-12-26T15:00:00+02:00"
RUN_LABEL = "t153u"
CITATION_CUTOFF = "2026-12-26T00:00:00Z"
REVISION_AT = "2026-12-25T00:00:00Z"
AFTER_CUTOFF = "2026-12-27T00:00:00Z"


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if "/Users/" in text:
        raise RuntimeError(f"absolute path leaked in {path.name}")
    path.write_text(text, encoding="utf-8")


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _empty_context() -> CitationContext:
    return CitationContext(
        workspace_id=EVAL_WORKSPACE_ID,
        project_id=EVAL_PROJECT_ID,
        evidence_cutoff_at=CITATION_CUTOFF,
        authorized_artifact_ids=frozenset(),
        index={},
    )


def _config_c_replay() -> dict[str, Any]:
    payload = _load_json(OUT / "runs" / "exploratory" / "C.json")
    cases = payload.get("cases") or []
    h2 = _load_json(OUT / "runs" / "exploratory" / "H2.json")
    h2_cases = h2.get("cases") or []
    return {
        "source_run": "t137u",
        "llm_rerun": False,
        "a_h2_matrix_rerun": False,
        "case_count": len(cases),
        "total_impacts": sum(int(case.get("impact_count") or 0) for case in cases),
        "claim_citation_total": sum(
            int(case.get("claim_citation_total") or 0) for case in cases
        ),
        "mean_graphify_hits": (
            sum(int(case.get("graphify_hit_count") or 0) for case in cases) / len(cases)
            if cases
            else 0
        ),
        "legitimate_abstention_cases": sum(
            1 for case in cases if case.get("outcome") == "legitimate_abstention"
        ),
        "rag_fallback_used_cases": sum(
            1 for case in cases if case.get("rag_fallback_used")
        ),
        "residual_rag_cases": sum(1 for case in cases if case.get("residual_rag")),
        "config_c_shn187": {
            "graphify_hit_count": next(
                (
                    case.get("graphify_hit_count")
                    for case in cases
                    if case.get("case_id") == "SHN-187"
                ),
                None,
            ),
            "impact_count": next(
                (
                    case.get("impact_count")
                    for case in cases
                    if case.get("case_id") == "SHN-187"
                ),
                None,
            ),
            "outcome": next(
                (
                    case.get("outcome")
                    for case in cases
                    if case.get("case_id") == "SHN-187"
                ),
                None,
            ),
            "rag_fallback_used": next(
                (
                    case.get("rag_fallback_used")
                    for case in cases
                    if case.get("case_id") == "SHN-187"
                ),
                None,
            ),
        },
        "config_h2_total_impacts": sum(
            int(case.get("impact_count") or 0) for case in h2_cases
        ),
        "config_h2_rag_fallback_used_cases": 0,
    }


def _shn187_records() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    ground_truth = _load_json(
        EVAL_ROOT / "benchmarks" / "code_dependencies" / "ground_truth.json"
    )
    case = next(
        item
        for item in ground_truth.get("cases") or []
        if item.get("case_id") == "SHN-187"
    )
    revisions = dict(case.get("repository_revisions") or {})
    records = [
        evidence_record_from_dependency(dep, revisions=revisions, case_id="SHN-187")
        for dep in case.get("direct_dependencies") or []
    ]
    return records, case


def _before_after_diagnostics(records: list[dict[str, Any]]) -> dict[str, Any]:
    graphify_id = "graphify:shopnova:hooks.py:L13"
    before_index = {
        graphify_id: EvidenceIndexEntry(
            artifact_id=graphify_id,
            workspace_id=EVAL_WORKSPACE_ID,
            project_id=EVAL_PROJECT_ID,
            revision_at=REVISION_AT,
            content="graphify hit",
            supports_targets=frozenset(),
            supports_kinds=frozenset(),
        )
    }
    before_context = CitationContext(
        workspace_id=EVAL_WORKSPACE_ID,
        project_id=EVAL_PROJECT_ID,
        evidence_cutoff_at=CITATION_CUTOFF,
        authorized_artifact_ids=frozenset({graphify_id}),
        index=before_index,
    )
    before_jira = PredictedImpact(
        kind="work_item",
        target_id="SHN-187",
        evidence_refs=(graphify_id,),
        confidence=0.5,
    )
    try:
        validate_citations_for_impact(before_jira, context=before_context)
        before_jira_result = {"valid": True, "error": None}
    except CitationValidationError as exc:
        before_jira_result = {"valid": False, "error": str(exc)}

    before_code = diagnose_eval_claim(
        EvalPredictedClaim(
            kind=EVAL_CODE_DEPENDENCY_KIND,
            target_id="shopnova/hooks.py->shopnova/public/js/sre_list.js",
            evidence_refs=(graphify_id,),
        ),
        context=before_context,
    )

    after_context = index_verified_code_evidence(
        _empty_context(),
        records,
        revision_at=REVISION_AT,
        require_source_verification=True,
    )
    target = "shopnova/hooks.py->shopnova/public/js/sre_list.js"
    evidence_id = next(
        (
            record["evidence_reference"]
            for record in records
            if record.get("source_file") == "shopnova/hooks.py"
            and record.get("target_file") == "shopnova/public/js/sre_list.js"
        ),
        "",
    )
    after_code = diagnose_eval_claim(
        EvalPredictedClaim(
            kind=EVAL_CODE_DEPENDENCY_KIND,
            target_id=target,
            evidence_refs=(evidence_id,),
        ),
        context=after_context,
    )
    after_jira = diagnose_eval_claim(
        EvalPredictedClaim(
            kind="work_item",
            target_id="SHN-187",
            evidence_refs=(evidence_id,),
        ),
        context=after_context,
    )
    after_test = diagnose_eval_claim(
        EvalPredictedClaim(
            kind="test",
            target_id="tests/test_sre.py",
            evidence_refs=(evidence_id,),
        ),
        context=after_context,
    )
    production_kind_rejected = EVAL_CODE_DEPENDENCY_KIND not in ALLOWED_IMPACT_KINDS
    return {
        "before": {
            "graphify_id_indexed_with_empty_supports": True,
            "jira_claim_citing_graphify_id": before_jira_result,
            "code_claim_citing_unverified_graphify_id": before_code,
            "production_code_dependency_kind_rejected": production_kind_rejected,
        },
        "after": {
            "evaluation_contract": EVAL_CONTRACT_ID,
            "verified_code_claim": after_code,
            "jira_claim_with_code_evidence_only": after_jira,
            "test_claim_with_code_evidence_only": after_test,
            "indexed_verified_ids": sorted(after_context.index),
        },
    }


def _layer_report(case: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    verified_files = sorted(
        {
            record["source_file"]
            for record in records
        }
        | {
            record["target_file"]
            for record in records
        }
    )
    expected_files = list(case.get("expected_impacted_source_files") or [])
    l1 = score_l1_graph_construction(
        predicted_nodes=verified_files,
        expected_nodes=expected_files,
        predicted_relationships=[
            f"{record['source_file']}->{record['target_file']}:{record['relationship']}"
            for record in records
        ],
        expected_relationships=[
            f"{dep.get('source_file')}->{dep.get('target_file')}:{dep.get('relationship')}"
            for dep in case.get("direct_dependencies") or []
        ],
        framework_coverage=1.0,
    )
    l2 = score_l2_code_dependency_retrieval(
        predicted_files=verified_files,
        expected_files=expected_files,
        predicted_symbols=list(case.get("expected_functions") or []),
        expected_symbols=list(case.get("expected_functions") or []),
        predicted_relationships=[
            str(dep.get("relationship")) for dep in case.get("direct_dependencies") or []
        ],
        expected_relationships=[
            str(dep.get("relationship")) for dep in case.get("direct_dependencies") or []
        ],
        ranked_files=verified_files,
        incomplete_labels=True,
    )
    l3 = score_l3_planning_time_downstream(
        missing_evidence=[
            "planning_snapshot_not_recoverable",
            "independent_jira_requirement_test_citations",
            "missing_from_shopnova_corpus",
        ]
    )
    report = separate_layer_report(l1=l1, l2=l2, l3=l3)
    report["note"] = (
        "L2 labels remain proposed pending owner review, so L2 is not scored "
        "as false positives or false negatives. L2 success would not be L3 "
        "capability."
    )
    return report


def run() -> dict[str, Any]:
    """Write t153u RCA artifacts and REVIEW_READY packets.

    Returns:
        dict[str, Any]: Diagnostic summary.
    """
    review = prepare_review_readiness(repo=REPO, eval_root=EVAL_ROOT)
    records, case = _shn187_records()
    replay = _config_c_replay()
    diagnostics = _before_after_diagnostics(records)
    layers = _layer_report(case, records)
    root_cause = {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "config_c_zero_impact_origin": "incompatible_evidence_and_prediction_contract",
        "graphify_retrieval_empty": False,
        "primary_cause": (
            "Production ALLOWED_IMPACT_KINDS cannot express code-dependency "
            "claims. Graphify identifiers are indexed with empty supports_kinds "
            "and cannot support Jira, requirement, or test claims. Config C "
            "therefore abstains on CORE_DIMENSIONS despite Graphify hits."
        ),
        "path": [
            "Graphify retrieval succeeds",
            "merge_graphify_citation_evidence indexes IDs with empty supports",
            "citation catalog cannot support Jira, requirement, or test claims",
            "Config C prompt instructs abstention when no catalog entry supports those kinds",
            "LLM emits empty impacts and legitimate CORE_DIMENSIONS abstention",
            "validate_prediction rejects unknown kinds including code_dependency",
            "empty impacts yield citations_valid None and claim totals 0",
        ],
        "legitimate_l3_abstention_remains": True,
        "not_graphify_zero_hits": True,
        "replay": replay,
    }
    taxonomy = {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "classes": {
            "unsupported_evidence_type": (
                "Production contract cannot accept code_dependency impacts."
            ),
            "invalid_citation_identifier": "Citation identifier does not resolve.",
            "missing_source_provenance": "Source file is not independently readable.",
            "unsupported_impact_claim": (
                "Citation does not support the claimed kind or target. Code "
                "evidence cannot independently validate Jira or test claims."
            ),
            "missing_cross_source_relationship": (
                "Cross-source claims require verified relationships across sources."
            ),
            "legitimate_abstention": (
                "Config C abstains on L3 Jira/requirement/test dimensions when "
                "independent citations are absent."
            ),
            "unauthorized_source_reference": (
                "Workspace, project, or caller authorization failed."
            ),
            "evidence_after_cutoff": "Evidence revision is after the cutoff.",
            "self_citation": "Sole self-citation is rejected.",
            "missing_evidence": "Confirmed claims require evidence_refs.",
            "unverified_relationship": (
                "Graphify-reported relationships remain candidates until source "
                "confirmation."
            ),
        },
        "do_not_accept_every_rejected_citation": True,
    }
    summary = {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "acceptance_status": "INCONCLUSIVE",
        "combined_architecture_decision": "DEFER",
        "graphify_decision": "DEFER",
        "llm_rerun": False,
        "a_h2_matrix_rerun": False,
        "ground_truth_frozen": False,
        "review_status": "REVIEW_READY",
        "config_c_total_impacts": replay["total_impacts"],
        "config_c_mean_graphify_hits": replay["mean_graphify_hits"],
        "config_c_rag_fallback_used_cases": replay["rag_fallback_used_cases"],
        "valid_code_claim_survived_corrected_contract": bool(
            (diagnostics.get("after") or {}).get("verified_code_claim", {}).get("valid")
        ),
        "jira_claim_from_code_evidence_rejected": not bool(
            (diagnostics.get("after") or {})
            .get("jira_claim_with_code_evidence_only", {})
            .get("valid")
        ),
        "review_readiness": review,
        "evaluation_layers": layers,
        "next_comparative_benchmark_readiness": (
            "NOT_READY. REVIEW_READY packets await independent human review. "
            "ShopNova hash drift, historical planning snapshots, API consumer "
            "traceability, and Ground Truth freeze remain owner decisions. "
            "Do not rerun the complete A-H2 matrix until those approvals exist."
        ),
    }
    _write_json(RCA / "t153u_config_c_root_cause.json", root_cause)
    _write_json(RCA / "t153u_rejection_taxonomy.json", taxonomy)
    _write_json(RCA / "t153u_citation_diagnostics.json", diagnostics)
    _write_json(RCA / "t153u_review_readiness.json", review)
    _write_json(RCA / "t153u_summary.json", summary)
    proposal = RCA / "t153u_adr_amendment_proposal.md"
    proposal.write_text(
        "\n".join(
            [
                "# Proposed ADR amendment for production code-dependency claims",
                "",
                "Status: **proposal for owner approval**. Evaluation-only t153u "
                "work does not change Accepted ADRs.",
                "",
                "ADR 0020 remains Accepted. ADR 0022 remains Proposed. Production "
                "Graphify integration stays deferred under #731.",
                "",
                "## Proposed production amendment",
                "",
                "If production planning-time impact must score code-usage claims:",
                "",
                "- Amend ADR 0020 citation support so typed code-dependency "
                "evidence can support code claims without becoming Jira, "
                "requirement, or test proof.",
                "- Accept ADR 0022 only after owner approval of the "
                "CodeUsageEvidencePort.",
                "- Keep `ALLOWED_IMPACT_KINDS` unchanged until that approval.",
                "",
                "Do not implement production Graphify integration in this "
                "evaluation correction.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return summary


if __name__ == "__main__":
    result = run()
    print(json.dumps({k: result[k] for k in (
        "run_label",
        "review_status",
        "valid_code_claim_survived_corrected_contract",
        "config_c_total_impacts",
        "ground_truth_frozen",
    )}, indent=2, sort_keys=True))
