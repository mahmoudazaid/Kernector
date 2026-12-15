#!/usr/bin/env python3
"""Exploratory #734 benchmark on anonymized ShopNova (all tickets).

Owner-authorized exploratory mode: inspects every ticket for observable
relationships and evidence retrieval. Does NOT invent ground truth, historical
snapshots, or acceptance-grade precision/recall. Acceptance gates stay closed.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(SPIKE))

from contracts.dataset import (  # noqa: E402
    DRIFT_STATUS,
    EXPECTED_OBSERVED_SHA256,
    load_shopnova_v1,
)
from contracts.evaluation_modes import (  # noqa: E402
    EvaluationMode,
    assert_modes_not_mixed,
    evaluate_acceptance_readiness,
    evaluate_exploratory_readiness,
    tag_result,
)

PRIMARY_TYPES = frozenset({"user_story", "bug", "technical_story", "task"})
API_HINT = re.compile(r"\b(api|openapi|oas|swagger|endpoint|contract)\b", re.I)
CONFLICT_HINT = re.compile(
    r"\b(conflict|contradict|supersede|obsolete|deprecat|replace|instead of)\b", re.I
)


def _git_sha() -> str:
    try:
        return (
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=REPO, stderr=subprocess.DEVNULL
            )
            .decode()
            .strip()
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _index_corpus(corpus: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        str(t["source_id"]): t
        for t in corpus
        if t.get("source_id") is not None
    }


def _rel_edges(ticket: dict[str, Any]) -> list[dict[str, str]]:
    edges: list[dict[str, str]] = []
    for rel in ticket.get("relationships") or []:
        if not isinstance(rel, dict):
            continue
        target = rel.get("target_id") or rel.get("source_id")
        if not target:
            continue
        edges.append(
            {
                "type": str(rel.get("type") or "unknown"),
                "direction": str(rel.get("direction") or "outward"),
                "target_id": str(target),
            }
        )
    return edges


def _retrieve_neighbors(
    ticket: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    edges = _rel_edges(ticket)
    found: list[dict[str, Any]] = []
    missing: list[str] = []
    by_type: Counter[str] = Counter()
    for edge in edges:
        by_type[edge["type"]] += 1
        neigh = by_id.get(edge["target_id"])
        if neigh is None:
            missing.append(edge["target_id"])
            continue
        found.append(
            {
                "source_id": neigh.get("source_id"),
                "source_type": neigh.get("source_type"),
                "title": (neigh.get("title") or "")[:120],
                "status": neigh.get("status"),
                "relationship_type": edge["type"],
            }
        )
    return {
        "edge_count": len(edges),
        "resolved_neighbors": len(found),
        "missing_targets": missing,
        "by_relationship_type": dict(by_type),
        "neighbors": found,
        "retrieval_coverage": (
            round(len(found) / len(edges), 4) if edges else None
        ),
    }


def _scenario_tags(ticket: dict[str, Any], retrieval: dict[str, Any]) -> list[str]:
    """Heuristic scenario tags — hypotheses, not ground truth."""
    tags: list[str] = []
    text = " ".join(
        str(ticket.get(k) or "")
        for k in ("title", "description", "content", "epic_name")
    )
    comps = ticket.get("components") or []
    rel_types = set((retrieval.get("by_relationship_type") or {}).keys())
    neighbors = retrieval.get("neighbors") or []

    if "Duplicate" in rel_types or CONFLICT_HINT.search(text):
        tags.append("superseded_or_conflict_hypothesis")
    if len(set(str(c) for c in comps)) >= 2:
        tags.append("cross_team_dependency_hypothesis")
    if API_HINT.search(text) or any(
        API_HINT.search(str(c)) for c in comps
    ):
        tags.append("api_breaking_change_hypothesis")
    test_links = [
        n
        for n in neighbors
        if str(n.get("source_type") or "").lower() in {"test", "test_plan", "test_execution"}
        or str(n.get("relationship_type") or "").lower().startswith("test")
    ]
    if test_links:
        tags.append("impacted_tests_observable")
    elif ticket.get("source_type") in PRIMARY_TYPES:
        tags.append("missing_test_link_hypothesis")
    if ticket.get("acceptance_criteria_checklist") and (
        "Epic Link" in rel_types or ticket.get("epic_name")
    ):
        tags.append("requirement_to_code_traceability_partial")
    if ticket.get("attachments") and ticket.get("relationships") and (
        ticket.get("test_plans") or test_links
    ):
        tags.append("cross_source_evidence_correlation")
    if any(str(n.get("status") or "") in {"Cancelled", "Done", "Closed"} for n in neighbors) and str(
        ticket.get("status") or ""
    ) in {"To Do", "Backlog", "Open", "Draft"}:
        tags.append("potentially_obsolete_context_hypothesis")
    if not tags and ticket.get("relationships"):
        tags.append("relationship_graph_only")
    return tags


def _evidence_flags(ticket: dict[str, Any]) -> dict[str, bool]:
    return {
        "has_description": bool(ticket.get("description") or ticket.get("content")),
        "has_acceptance_criteria": bool(ticket.get("acceptance_criteria_checklist")),
        "has_relationships": bool(ticket.get("relationships")),
        "has_attachments": bool(ticket.get("attachments")),
        "has_test_plans": bool(ticket.get("test_plans")),
        "has_manual_test_steps": bool(ticket.get("manual_test_steps")),
        "has_components": bool(ticket.get("components")),
    }


def run_exploratory(corpus: list[dict[str, Any]]) -> dict[str, Any]:
    """Inspect all tickets; measure retrieval against corpus adjacency."""
    by_id = _index_corpus(corpus)
    cases: list[dict[str, Any]] = []
    scenario_counts: Counter[str] = Counter()
    evidence_counts: Counter[str] = Counter()
    retrieval_scores: list[float] = []
    primary = 0
    with_rels = 0
    excluded: list[dict[str, str]] = []

    for ticket in corpus:
        sid = str(ticket.get("source_id") or "")
        if not sid:
            excluded.append({"reason": "missing_source_id", "title": str(ticket.get("title") or "")[:80]})
            continue
        retrieval = _retrieve_neighbors(ticket, by_id)
        flags = _evidence_flags(ticket)
        for k, v in flags.items():
            if v:
                evidence_counts[k] += 1
        tags = _scenario_tags(ticket, retrieval)
        for tag in tags:
            scenario_counts[tag] += 1
        st = str(ticket.get("source_type") or "").lower()
        if st in PRIMARY_TYPES:
            primary += 1
        if retrieval["edge_count"]:
            with_rels += 1
            if retrieval["retrieval_coverage"] is not None:
                retrieval_scores.append(float(retrieval["retrieval_coverage"]))

        cases.append(
            {
                "source_id": sid,
                "source_type": st,
                "title": (ticket.get("title") or "")[:160],
                "status": ticket.get("status"),
                "scenario_tags": tags,
                "evidence_flags": flags,
                "retrieval": {
                    "edge_count": retrieval["edge_count"],
                    "resolved_neighbors": retrieval["resolved_neighbors"],
                    "missing_target_count": len(retrieval["missing_targets"]),
                    "retrieval_coverage": retrieval["retrieval_coverage"],
                    "by_relationship_type": retrieval["by_relationship_type"],
                },
                "label_kind": "proxy_heuristic",
                "ground_truth": None,
                "expected_impact": None,
                "temporal_leakage_risk": "retrospective_corpus_no_planning_cutoff",
                "note": (
                    "Observed corpus relationships only; not planning-time validation. "
                    "Scenario tags are hypotheses, not dual-reviewed GT."
                ),
            }
        )

    # Concrete examples for business-value scenarios (evidence-backed only).
    examples: list[dict[str, Any]] = []
    wanted = [
        "impacted_tests_observable",
        "missing_test_link_hypothesis",
        "cross_source_evidence_correlation",
        "api_breaking_change_hypothesis",
        "superseded_or_conflict_hypothesis",
        "cross_team_dependency_hypothesis",
        "requirement_to_code_traceability_partial",
        "potentially_obsolete_context_hypothesis",
    ]
    used_ids: set[str] = set()
    for tag in wanted:
        for case in cases:
            if tag not in case["scenario_tags"] or case["source_id"] in used_ids:
                continue
            if case["source_type"] not in PRIMARY_TYPES and tag != "impacted_tests_observable":
                continue
            full = by_id[case["source_id"]]
            retrieval = _retrieve_neighbors(full, by_id)
            examples.append(
                {
                    "input_ticket": {
                        "source_id": case["source_id"],
                        "source_type": case["source_type"],
                        "title": case["title"],
                        "status": case["status"],
                    },
                    "scenario_tag": tag,
                    "expected_impact": None,
                    "expected_impact_note": "Not independently established — dual review unavailable",
                    "actual_detected_impact": {
                        "resolved_neighbors": retrieval["resolved_neighbors"],
                        "relationship_types": retrieval["by_relationship_type"],
                        "neighbor_sample": retrieval["neighbors"][:8],
                    },
                    "supporting_evidence": {
                        "evidence_flags": case["evidence_flags"],
                        "retrieval_coverage": retrieval["retrieval_coverage"],
                    },
                    "missed_evidence": {
                        "missing_relationship_targets": retrieval["missing_targets"][:20],
                        "note": "Targets referenced but absent from corpus adjacency",
                    },
                    "incorrect_findings": None,
                    "incorrect_findings_note": "No GT to score incorrect findings against",
                    "root_cause": (
                        "Exploratory corpus probe only — Config A AI ask / Graphify / "
                        "oasdiff paths not executed"
                    ),
                    "recommended_improvement": (
                        "Freeze dual-reviewed GT with planning snapshots; enable Config A "
                        "ask + #608/#738 integrations for measured impact"
                    ),
                    "observation_vs_hypothesis": "hypothesis_tagged_from_observable_fields",
                }
            )
            used_ids.add(case["source_id"])
            break

    mean_retrieval = (
        round(sum(retrieval_scores) / len(retrieval_scores), 4)
        if retrieval_scores
        else None
    )

    return {
        "mode": EvaluationMode.EXPLORATORY.value,
        "acceptance_grade": False,
        "exploratory": True,
        "measured": True,
        "measurement_scope": "corpus_relationship_retrieval_and_evidence_coverage",
        "sample_size": len(cases),
        "tickets_inspected": len(corpus),
        "exclusions": excluded,
        "exclusion_count": len(excluded),
        "primary_change_candidates": primary,
        "tickets_with_relationships": with_rels,
        "mean_relationship_retrieval_coverage": mean_retrieval,
        "retrieval_quality": [
            {
                "config": "A_corpus_probe",
                "metric": "mean_relationship_retrieval_coverage",
                "value": mean_retrieval,
                "status": "EXPLORATORY",
                "n": len(retrieval_scores),
            }
        ],
        "evidence_coverage": dict(evidence_counts),
        "scenario_distribution": dict(scenario_counts),
        "precision_recall": [],  # no independent GT — never fabricate
        "latency": [],
        "cost_accuracy": [],
        "failure_distribution": [
            {
                "category": "missing_relationship_targets",
                "count": sum(c["retrieval"]["missing_target_count"] for c in cases),
                "status": "EXPLORATORY",
            },
            {
                "category": "primary_without_test_link_hypothesis",
                "count": scenario_counts.get("missing_test_link_hypothesis", 0),
                "status": "EXPLORATORY",
            },
        ],
        "cases_summary_path_note": "Full per-ticket cases omitted from dashboard embed; examples retained",
        "concrete_examples": examples,
        "limitations": [
            "Retrospective corpus — no planning_revision_id / evidence_cutoff_at; temporal leakage uncontrolled",
            "Scenario tags are proxy heuristics, not dual-reviewed ground truth",
            "Precision/recall/F1 omitted — no frozen independent labels",
            "Config A AI ask / assemble against live index not executed (auth + eligible freeze)",
            "Not planning-time validation; do not present as acceptance",
        ],
        "configurations_executed": {
            "A": {
                "status": "EXPLORATORY",
                "partial": True,
                "what_ran": "Offline corpus relationship retrieval + evidence coverage on all tickets",
                "what_did_not_run": "AskKnowledge impact reasoning / citation validation against workspace index",
            },
            "F": {
                "status": "DOCUMENTATION_VERIFIED",
                "partial": False,
                "what_ran": "Competitor documentation matrices F1–F13 (no tenant execution)",
            },
        },
    }


def configuration_status_report() -> dict[str, Any]:
    """Authoritative A–G / F status with blockers for unavailable configs."""
    return {
        "A": {
            "status": "EXPLORATORY",
            "exploratory_executed": True,
            "acceptance_executed": False,
            "blocker_acceptance": "eligible_core=0; drift awaiting reapproval; no dual-reviewed GT",
            "missing_dependency": "approved corpus + frozen GT + workspace auth for AskKnowledge",
            "related_issues": ["#734", "#725"],
            "required_action": "Owner reapproval + GT freeze, then poc/runner.py measured run",
        },
        "B": {
            "status": "BLOCKED",
            "exploratory_executed": False,
            "acceptance_executed": False,
            "blocker": "Graphify-assisted path not integrated",
            "missing_dependency": "Graphify MCP indexing + Kernector adapter",
            "related_issues": ["#608"],
            "required_action": "Complete #608 or mark out of Phase 1 scope",
        },
        "C": {
            "status": "BLOCKED",
            "exploratory_executed": False,
            "acceptance_executed": False,
            "blocker": "Graphify-primary same dependency as B",
            "missing_dependency": "Graphify MCP",
            "related_issues": ["#608"],
            "required_action": "Same as B",
        },
        "D": {
            "status": "BLOCKED",
            "exploratory_executed": False,
            "acceptance_executed": False,
            "blocker": "oasdiff-only awaits contract-change architecture",
            "missing_dependency": "oasdiff wiring / OpenAPI revision fixtures",
            "related_issues": ["#738"],
            "required_action": "Land #738 or provide approved OpenAPI revision pairs",
        },
        "E": {
            "status": "BLOCKED",
            "exploratory_executed": False,
            "acceptance_executed": False,
            "blocker": "Hybrid path blocked on D + acceptance-ready cases",
            "missing_dependency": "#738 + frozen GT + multi-source packs",
            "related_issues": ["#738", "#734"],
            "required_action": "Unblock A (acceptance) and D first",
        },
        "F": {
            "status": "DOCUMENTATION_VERIFIED",
            "exploratory_executed": True,
            "acceptance_executed": False,
            "blocker_hands_on": "Competitor tenants not authorized",
            "missing_dependency": "Trial licenses per F1–F13",
            "related_issues": ["#733", "#734"],
            "required_action": "Obtain authorized trials; do not simulate scores",
        },
        "G": {
            "status": "BLOCKED",
            "exploratory_executed": False,
            "acceptance_executed": False,
            "blocker": "External toolchain stub fail-closed",
            "missing_dependency": "Live Graphify + Claude Code + Jira MCP sessions",
            "related_issues": ["#734"],
            "required_action": "Replace stub after indexed repos + same snapshot discipline as A",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=SPIKE / "runs" / "exploratory_results.json",
        help="Write exploratory results JSON",
    )
    args = parser.parse_args()

    dataset = load_shopnova_v1(REPO / "data" / "eval" / "datasets" / "shopnova" / "v1")
    exp_gate = evaluate_exploratory_readiness(
        dataset, owner_authorized_anonymized_corpus=True
    )
    acc_gate = evaluate_acceptance_readiness(
        dataset,
        eligible_core=0,
        dual_review_capacity=False,
        planning_snapshots_present=False,
        frozen_gt_count=0,
    )
    if not exp_gate.allowed:
        raise SystemExit(f"exploratory blocked: {exp_gate.reasons}")

    hash_match_pin = dataset.corpus_sha256 == EXPECTED_OBSERVED_SHA256
    approved = str(dataset.meta.get("approved_corpus_sha256") or "")
    integrity = {
        "corpus_sha256": dataset.corpus_sha256,
        "expected_observed_sha256": EXPECTED_OBSERVED_SHA256,
        "matches_pinned_observed": hash_match_pin,
        "approved_corpus_sha256": approved,
        "matches_approved": dataset.corpus_sha256 == approved,
        "integrity_status": dataset.integrity_status,
        "drift_investigation": (
            "Observed corpus SHA matches the pinned EXPECTED_OBSERVED_SHA256. "
            "integrity_status remains corpus_hash_drift_awaiting_reapproval because "
            "approved_corpus_sha256 differs. Owner authorized exploratory use without "
            "silent acceptance reapproval — acceptance stays INCONCLUSIVE."
        ),
        "silently_approved": False,
    }

    exploratory = run_exploratory(dataset.corpus)
    envelope = tag_result(
        mode=EvaluationMode.EXPLORATORY,
        measured=True,
        metrics={
            "mean_relationship_retrieval_coverage": exploratory[
                "mean_relationship_retrieval_coverage"
            ],
            "tickets_inspected": exploratory["tickets_inspected"],
            "primary_change_candidates": exploratory["primary_change_candidates"],
        },
    )
    assert_modes_not_mixed(envelope, {"mode": "acceptance", "acceptance_grade": False})

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit_sha": _git_sha(),
        "dataset_id": dataset.meta.get("dataset_id"),
        "ticket_count": len(dataset.corpus),
        "integrity": integrity,
        "mode_gates": {
            "exploratory": {
                "allowed": exp_gate.allowed,
                "reasons": list(exp_gate.reasons),
            },
            "acceptance": {
                "allowed": acc_gate.allowed,
                "inconclusive": acc_gate.acceptance_inconclusive,
                "reasons": list(acc_gate.reasons),
            },
        },
        "configurations": configuration_status_report(),
        "exploratory": exploratory,
        "acceptance": {
            "mode": EvaluationMode.ACCEPTANCE.value,
            "status": "INCONCLUSIVE",
            "acceptance_grade": False,
            "measured": False,
            "eligible_core": 0,
            "precision": None,
            "recall": None,
            "f1": None,
            "thresholds_relaxed": False,
            "note": "Acceptance gates preserved; unmet requirements → INCONCLUSIVE",
        },
        "disclaimer": (
            "Exploratory results are not planning-time validation and must not be "
            "presented as acceptance-grade PROTOCOL outcomes."
        ),
    }
    # Drop bulky per-ticket list from committed artifact; keep aggregates + examples.
    # (cases were never attached — only summaries)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "wrote": str(args.out.relative_to(REPO)),
                "tickets_inspected": exploratory["tickets_inspected"],
                "mean_retrieval": exploratory["mean_relationship_retrieval_coverage"],
                "examples": len(exploratory["concrete_examples"]),
                "acceptance": "INCONCLUSIVE",
                "integrity_status": dataset.integrity_status,
                "drift": dataset.integrity_status == DRIFT_STATUS,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
