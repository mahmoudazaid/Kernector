#!/usr/bin/env python3
"""Generate the #733 comparative benchmark report.

This is the only writer of #733 consolidated artifacts. Outputs are
deterministic, privacy-scanned, and written under deliverables/733/.
The canonical dashboard is the 12-tab t191u report. Use --out to write
generated JSON/markdown artifacts without overwriting that dashboard.
Historical #733 snapshots stay under history/previous_runs/. Measured run
artifacts are consumed when present. Historical #734 deliverable files under
history/734/ are not overwritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from dashboard_733_html import render_html

SCRIPTS = Path(__file__).resolve().parent
SPIKE = SCRIPTS.parent
REPO = Path(__file__).resolve().parents[5]
if str(SPIKE) not in sys.path:
    sys.path.insert(0, str(SPIKE))
from contracts.competitor_matrix import COMPETITOR_CAPABILITY_KEYS  # noqa: E402
from dashboard_733_standard import (  # noqa: E402
    compact_run_id,
    current_results_manifest,
    enrich_dashboard,
    file_sha256,
    history_snapshot,
    validate_report_consistency,
)
CANONICAL_OUT = SPIKE / "deliverables" / "733"
OUT = CANONICAL_OUT
COMP = SPIKE / "competitors"
PUBLIC_OPENAPI_MANIFEST = (
    REPO / "data" / "eval" / "datasets" / "openapi" / "v1" / "manifest.json"
)
ARTIFACT_RELPATHS = {
    "README.md": "README.md",
    "comparative_dashboard.html": "comparative_dashboard.html",
    "benchmark_manifest.json": "results/benchmark_manifest.json",
    "current_results_manifest.json": "results/current_results_manifest.json",
    "benchmark_execution_results.json": "results/benchmark_execution_results.json",
    "configuration_comparison.json": "results/configuration_comparison.json",
    "statistical_analysis.json": "results/statistical_analysis.json",
    "executive_summary.md": "analysis/executive_summary.md",
    "architecture_recommendations.md": "analysis/architecture_recommendations.md",
    "architecture_tradeoffs.md": "analysis/architecture_tradeoffs.md",
    "competitive_advantage_report.md": "analysis/competitive_advantage_report.md",
    "roadmap_recommendations.md": "analysis/roadmap_recommendations.md",
    "failure_analysis.json": "analysis/failure_analysis.json",
    "acceptance_traceability.json": "validation/acceptance_traceability.json",
    "continuation_contract.json": "validation/continuation_contract.json",
    "unblock_register.json": "validation/unblock_register.json",
}
REQUIRED_SECTIONS = (
    "Executive summary and latest execution status",
    "Complete configuration comparison",
    "Dataset comparison",
    "Graphify standalone evaluation",
    "Graphify incremental value",
    "Graphify root-cause analysis",
    "oasdiff standalone evaluation",
    "OpenAPI normalization results",
    "oasdiff classification results",
    "oasdiff incremental value",
    "Combined Graphify and oasdiff evaluation",
    "Citation grounding improvements",
    "Before-versus-after comparison",
    "Scenario-level results",
    "Precision, Recall, F1 and confidence intervals",
    "Latency, cost and resource consumption",
    "Competitor comparison F1–F14",
    "SaaS and Open Source implications",
    "Architecture decisions",
    "Remaining blockers and acceptance status",
)
SHOPNOVA_META = REPO / "data" / "eval" / "datasets" / "shopnova" / "v1" / "dataset_meta.json"
PRIVATE_META = REPO / "data" / "eval" / "private" / "oie-orange-v1" / "dataset_meta.json"
PRIVATE_ENV = "KERNECTOR_EVAL_PRIVATE_DATASET_ROOT"
RUNS = CANONICAL_OUT / "runs"
HISTORY = CANONICAL_OUT / "history" / "previous_runs" / "phase1"
HISTORY_734 = CANONICAL_OUT / "history" / "734"
COMMITTED_PRIVATE_META = CANONICAL_OUT / "results" / "private_corpus_meta.json"
REPORT_PHASE = 2
REPORT_VERSION = 2

ALLOWLIST = (
    "is_private",
    "corpus_sha256",
    "item_count",
    "integrity_status",
    "acceptance_status",
)
DENYLIST = (
    "source_type_counts",
    "KERNECTOR_EVAL_PRIVATE_DATASET_ROOT",
    "oie-orange-v1",
    "relationship_type_counts",
    "DatasetFingerprint",
    "data/eval/private/",
)
PROTECTED_734 = (
    HISTORY_734 / "benchmark_results.json",
    HISTORY_734 / "competitive_dashboard.html",
    HISTORY_734 / "executive_summary.md",
    HISTORY_734 / "dashboard_data.json",
)
PROTOCOL_PRECISION = 0.90
PROTOCOL_RECALL = 0.80
NULL_METRIC_FIELDS = (
    "precision",
    "recall",
    "f1",
    "ci95_precision",
    "ci95_recall",
    "cost_per_analysis_usd",
    "latency_p50_ms",
    "latency_p95_ms",
    "sample_size",
)

# Display names are reader-facing aliases of the #733 / #734 configuration matrix.
# Canonical protocol names remain: A AI-only RAG, B Graphify-assisted, C Graphify-primary,
# D oasdiff-only, E oasdiff + AI + cross-source evidence, F competitor baselines,
# G Graphify + Claude Code + Jira MCP, G+oasdiff variant.
CONFIG_DISPLAY_NAMES: dict[str, str] = {
    "A": "Kernector — Baseline RAG",
    "B": "Kernector — Graphify-Assisted RAG",
    "C": "Kernector — Graphify-Primary Retrieval",
    "D": "oasdiff — Standalone API Change Detection",
    "E": "Kernector — oasdiff + AI + Cross-Source Evidence",
    "H1": "Kernector — RAG + Graphify + oasdiff",
    "H2": "Kernector — Graphify-primary + oasdiff",
    "F": "External Competitor Solutions",
    "G": "External Toolchain — Graphify + Claude Code + Jira MCP",
    "G+oasdiff": "External Toolchain + oasdiff",
}

COMPETITOR_PRODUCT_NAMES: dict[str, str] = {
    "F1": "Atlassian Jira Planner / Rovo / Teamwork Graph",
    "F2": "Optic",
    "F3": "itemis ANALYZE",
    "F4": "Teamscale",
    "F5": "PactFlow",
    "F6": "Bump.sh",
    "F7": "CodeScene",
    "F8": "Tricentis SeaLights",
    "F9": "Sourcegraph",
    "F10": "Atlas",
    "F11": "CAST Imaging",
    "F12": "Xray AI Hub",
    "F13": "SonarQube",
    "F14": "Graphify Commercial",
}

CONFIG_ROWS: dict[str, dict[str, Any]] = {
    "A": {
        "id": "A",
        "display_name": CONFIG_DISPLAY_NAMES["A"],
        "status": "exploratory_partial",
        "blocker": (
            "Acceptance blocked: eligible_core=0; corpus hash drift awaiting "
            "reapproval; no frozen GT. Exploratory AskKnowledge may run and is "
            "not acceptance-grade."
        ),
    },
    "B": {
        "id": "B",
        "display_name": CONFIG_DISPLAY_NAMES["B"],
        "status": "blocked",
        "blocker": (
            "#608 Graphify evaluation remains INCONCLUSIVE; no product Graphify "
            "fusion path. Production Graphify adapter is #731 work, not #733. "
            "Evaluation-side Graphify CLI is available for exploratory probes."
        ),
    },
    "C": {
        "id": "C",
        "display_name": CONFIG_DISPLAY_NAMES["C"],
        "status": "blocked",
        "blocker": (
            "#608 Graphify evaluation remains INCONCLUSIVE; Graphify-primary "
            "acceptance path unreadiness. Production Graphify adapter is #731 "
            "work, not #733. Exploratory Graphify CLI retrieval may be measured "
            "without frozen ground truth."
        ),
    },
    "D": {
        "id": "D",
        "display_name": CONFIG_DISPLAY_NAMES["D"],
        "status": "blocked",
        "blocker": (
            "Config D harness is wired to landed #737/#738 ingest and compare. "
            "Pinned oasdiff runtime is available. Dataset same-contract OpenAPI "
            "revision pairs are required for corpus scoring. No frozen GT."
        ),
    },
    "E": {
        "id": "E",
        "display_name": CONFIG_DISPLAY_NAMES["E"],
        "status": "blocked",
        "blocker": (
            "Config E harness combines #738 oasdiff evidence with Config A ask/"
            "citations. Dataset same-contract OpenAPI revision pairs remain "
            "unavailable. Runtime hybrid probes may consume persisted D evidence. "
            "No frozen GT."
        ),
    },
    "H1": {
        "id": "H1",
        "display_name": CONFIG_DISPLAY_NAMES["H1"],
        "status": "blocked",
        "blocker": (
            "Evaluation-only RAG + Graphify + oasdiff. Dataset same-contract "
            "OpenAPI revision pairs are required for corpus scoring. Runtime "
            "hybrid probes may consume persisted D evidence. Production "
            "Graphify adapter remains #731. No frozen GT."
        ),
    },
    "H2": {
        "id": "H2",
        "display_name": CONFIG_DISPLAY_NAMES["H2"],
        "status": "blocked",
        "blocker": (
            "Evaluation-only Graphify-primary + oasdiff. Dataset same-contract "
            "OpenAPI revision pairs are required for corpus scoring. Runtime "
            "hybrid probes may consume persisted D evidence. Production "
            "Graphify adapter remains #731. No frozen GT."
        ),
    },
    "F": {
        "id": "F",
        "display_name": CONFIG_DISPLAY_NAMES["F"],
        "status": "documentation_verified",
        "blocker": (
            "Hands-on F1–F14 competitor tenants not authorized; matrices are "
            "documentation research. Unavailable hands-on stays INCONCLUSIVE."
        ),
    },
    "G": {
        "id": "G",
        "display_name": CONFIG_DISPLAY_NAMES["G"],
        "status": "blocked_stub",
        "blocker": (
            "External toolchain stub is fail-closed; live Graphify + Claude Code "
            "+ Jira MCP not recorded."
        ),
    },
    "G+oasdiff": {
        "id": "G+oasdiff",
        "display_name": CONFIG_DISPLAY_NAMES["G+oasdiff"],
        "status": "blocked",
        "blocker": "Depends on live G run plus local pinned oasdiff; variant=oasdiff not executed.",
    },
}

F_EXECUTION = {
    "F1": "blocked_no_access",
    "F2": "documentation_only",
    "F3": "blocked_no_access",
    "F4": "blocked_no_access",
    "F5": "blocked_no_access",
    "F6": "documentation_only",
    "F7": "documentation_only",
    "F8": "documentation_only",
    "F9": "documentation_only",
    "F10": "not_applicable_future",
    "F11": "blocked_no_access",
    "F12": "blocked_no_access",
    "F13": "documentation_only",
    "F14": "documentation_only",
}

ORIGINAL_ACS: tuple[tuple[str, str, str], ...] = (
    ("All required dependencies verified", "SATISFIED", "SATISFIED"),
    ("All eligible configurations executed", "BLOCKED", "BLOCKED"),
    ("Blocked configurations documented with explicit reasons", "SATISFIED", "PENDING"),
    ("Results reproducible from pinned inputs", "PENDING", "PENDING"),
    ("Existing #734 statistical gates applied without relaxation", "SATISFIED", "PENDING"),
    ("Competitor evidence matrix updated", "SATISFIED", "PENDING"),
    ("Hands-on and documentation-based results clearly separated", "SATISFIED", "PENDING"),
    ("Graphify incremental value quantified", "BLOCKED", "BLOCKED"),
    ("oasdiff incremental value quantified", "BLOCKED", "BLOCKED"),
    ("RAG retention or replacement recommendation justified", "BLOCKED", "BLOCKED"),
    ("Competitive differentiation supported by evidence", "BLOCKED", "BLOCKED"),
    ("Minimum effective architecture identified", "BLOCKED", "BLOCKED"),
    ("Consolidated dashboard and executive summary delivered", "PENDING", "PENDING"),
    ("Roadmap recommendations linked to existing backlog items", "SATISFIED", "PENDING"),
    ("No duplicate benchmark tickets or PRs", "SATISFIED", "PENDING"),
    ("Owner reviews and approves the final conclusions", "PENDING", "PENDING"),
)


class ReportGenerationError(RuntimeError):
    """Raised when pinned inputs or privacy checks fail closed."""


def _git_sha() -> str:
    try:
        return (
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=REPO, stderr=subprocess.DEVNULL
            )
            .decode()
            .strip()
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReportGenerationError("unable to pin git commit SHA") from exc


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    if not path.is_file():
        raise ReportGenerationError(f"missing required input: {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))


def _optional_json(path: Path) -> dict[str, Any]:
    """Load an optional JSON object, or return an empty mapping."""
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _rca_roots() -> tuple[Path, ...]:
    """Return RCA lookup roots, falling back to the canonical deliverable tree."""
    if OUT == CANONICAL_OUT:
        return (OUT,)
    return (OUT, CANONICAL_OUT)


def _rca_json(name: str) -> dict[str, Any]:
    """Load an RCA artifact from the nested RCA directories."""
    for root in _rca_roots():
        for candidate in (
            root / "rca" / "graphify" / name,
            root / "rca" / "oasdiff" / name,
            root / "rca" / "citation_grounding" / name,
        ):
            if candidate.is_file():
                return _optional_json(candidate)
    return {}


def _pct(value: Any) -> str:
    """Format a 0-1 diagnostic score as a percentage, or N/A.

    Args:
        value (Any): Numeric ratio in ``[0, 1]``, or a missing value.

    Returns:
        str: Percentage text, ``N/A``, or the original string representation.
    """
    if value is None:
        return "N/A"
    try:
        return f"{float(value) * 100:.2f}%"
    except (TypeError, ValueError):
        return str(value)


def _t61u_variant_row(variant: str) -> dict[str, Any]:
    """Build one G1-G6 diagnostic comparison row from committed RCA scores.

    Prefers post-merge t137u scores when present and keeps t61u scores as the
    historical fallback.

    Args:
        variant (str): Variant identifier such as ``g3``.

    Returns:
        dict[str, Any]: Compact diagnostic metrics for dashboard tables.
    """
    score = _rca_json(f"t137u_{variant}_score.json") or _rca_json(
        f"t61u_{variant}_score.json"
    )
    resources = _rca_json("t61u_graphify_resources.json").get(variant.upper()) or {}
    retrieval = score.get("retrieval") or {}
    selected = score.get("selected") or {}
    held_out = score.get("held_out_retrieval") or {}
    held_out_sel = score.get("held_out_selected") or {}
    rel = score.get("relationships") or {}
    return {
        "variant": variant.upper(),
        "retrieval_precision": retrieval.get("precision"),
        "retrieval_recall": retrieval.get("recall"),
        "retrieval_f1": retrieval.get("f1"),
        "retrieval_fp": retrieval.get("false_positive"),
        "retrieval_fn": retrieval.get("false_negative"),
        "mean_hit_count": retrieval.get("mean_hit_count"),
        "mean_elapsed_ms": retrieval.get("mean_elapsed_ms"),
        "selected_precision": selected.get("precision"),
        "selected_recall": selected.get("recall"),
        "selected_f1": selected.get("f1"),
        "mean_selected_count": selected.get("mean_hit_count"),
        "mean_discarded_by_selection": score.get("mean_files_discarded_by_selection"),
        "held_out_retrieval_precision": held_out.get("precision"),
        "held_out_retrieval_recall": held_out.get("recall"),
        "held_out_retrieval_f1": held_out.get("f1"),
        "held_out_retrieval_fp": held_out.get("false_positive"),
        "held_out_retrieval_fn": held_out.get("false_negative"),
        "held_out_retrieval_mean_elapsed_ms": held_out.get("mean_elapsed_ms"),
        "held_out_retrieval_mean_hit_count": held_out.get("mean_hit_count"),
        "held_out_selected_precision": held_out_sel.get("precision"),
        "held_out_selected_recall": held_out_sel.get("recall"),
        "held_out_selected_f1": held_out_sel.get("f1"),
        "held_out_selected_fp": held_out_sel.get("false_positive"),
        "held_out_selected_fn": held_out_sel.get("false_negative"),
        "direct_recall": rel.get("direct_recall"),
        "cross_repository_recall": rel.get("cross_repository_recall"),
        "cpu_seconds": resources.get("cpu_seconds"),
        "max_rss_mb": resources.get("max_rss_mb"),
        "wall_ms": resources.get("wall_ms"),
        "indexing_elapsed_ms": resources.get("indexing_elapsed_ms"),
        "indexed_file_count": resources.get("indexed_file_count"),
        "dual_reviewed": False,
        "acceptance_grade": False,
    }


def _t61u_variant_comparison() -> dict[str, Any]:
    """Return G1-G6 diagnostic comparison payload.

    Returns:
        dict[str, Any]: Variant rows, split metadata, and diagnostic notes.
    """
    rows = [_t61u_variant_row(f"g{i}") for i in range(1, 7)]
    summary = _rca_json("t61u_summary.json")
    split = _rca_json("t61u_split.json")
    return {
        "evidence_category": "DIAGNOSTIC",
        "acceptance_grade": False,
        "best_non_diagnostic_graphify": summary.get(
            "best_graphify_variant_excluding_g2_diagnostic"
        ),
        "g2_note": (
            "G2 ShopNova-only retrieval is diagnostic only. ERPNext and Frappe "
            "are not permanently excluded to raise precision."
        ),
        "split_policy": split.get("policy"),
        "tuning_case_count": len(split.get("tuning_case_ids") or []),
        "held_out_case_count": len(split.get("held_out_case_ids") or []),
        "labels_not_used_to_choose_split": split.get("labels_not_used_to_choose_split"),
        "rows": rows,
        "note": (
            "Standalone code-dependency scores use independently written expected "
            "files. They are not Jira impact scores and are not acceptance-grade. "
            "Citation validity is not impact-detection accuracy."
        ),
    }


def _t61u_graphify_vs_deterministic() -> str:
    """Summarize Graphify G3 versus deterministic G6 diagnostic scores.

    Returns:
        str: Reader-facing comparison of retrieval and selected-evidence F1.
    """
    g3 = _t61u_variant_row("g3")
    g6 = _t61u_variant_row("g6")
    return (
        f"G3 Graphify retrieval P={_pct(g3.get('retrieval_precision'))} "
        f"R={_pct(g3.get('retrieval_recall'))} F1={_pct(g3.get('retrieval_f1'))} "
        f"mean_hits={g3.get('mean_hit_count')} latency_ms={g3.get('mean_elapsed_ms')} "
        f"selected F1={_pct(g3.get('selected_f1'))}. "
        f"G6 deterministic retrieval P={_pct(g6.get('retrieval_precision'))} "
        f"R={_pct(g6.get('retrieval_recall'))} F1={_pct(g6.get('retrieval_f1'))} "
        f"mean_hits={g6.get('mean_hit_count')} latency_ms={g6.get('mean_elapsed_ms')} "
        f"selected F1={_pct(g6.get('selected_f1'))}. "
        "G6 is faster and retrieves more expected files, but selected-evidence "
        "F1 remains below Graphify G3. G6 does not replace Graphify, and Graphify "
        "does not justify production adoption while retrieval precision stays near 3%."
    )


def _oasdiff_variant_metrics(payload: dict[str, Any], key: str) -> dict[str, Any]:
    """Return one oasdiff metric block, defaulting missing values to None.

    Args:
        payload (dict[str, Any]): Variant payload containing metric blocks.
        key (str): Metric block name such as ``public_metrics``.

    Returns:
        dict[str, Any]: Accuracy, precision, recall, F1, and error counts.
    """
    block = payload.get(key) or {}
    return {
        "accuracy": block.get("accuracy"),
        "precision": block.get("precision"),
        "recall": block.get("recall"),
        "f1": block.get("f1"),
        "unknown_rate": block.get("unknown_rate"),
        "false_positive": block.get("false_positive"),
        "false_negative": block.get("false_negative"),
    }


def _t61u_oasdiff_comparison() -> dict[str, Any]:
    """Return O1-O5 diagnostic comparison without specification bodies.

    Returns:
        dict[str, Any]: Compact variant metrics and ingest diagnostics.
    """
    current = _rca_json("t61u_oasdiff_variants.json")
    historical = _rca_json("t61u_oasdiff_variants_eval_compat_v1.json")
    o1 = current.get("O1") or {}
    o2 = current.get("O2") or {}
    o3 = current.get("O3") or {}
    o4 = current.get("O4") or {}
    o5 = current.get("O5") or {}
    v1_o3 = (historical.get("O3") or {}).get("controlled_metrics") or {}
    return {
        "evidence_category": "DIAGNOSTIC",
        "acceptance_grade": False,
        "policy_version": current.get("policy_version"),
        "historical_policy_preserved": historical.get("policy_version")
        or "eval.compat.v1",
        "controlled_mutations_are_not_historical": current.get(
            "controlled_mutations_are_not_historical"
        ),
        "O1_native_cli": {
            "public_raw_detection_as_breaking_proxy": _oasdiff_variant_metrics(
                o1, "metrics_raw_detection_as_breaking_proxy"
            ),
            "controlled_raw_detection_as_breaking_proxy": _oasdiff_variant_metrics(
                o1, "controlled_metrics_raw_detection_as_breaking_proxy"
            ),
            "note": "Raw engine detection is reported separately from Kernector classification.",
        },
        "O2_current_kernector": {
            "public_ingest_ok": o2.get("public_ingest_ok"),
            "controlled_ingest_ok": o2.get("controlled_ingest_ok"),
            "public": _oasdiff_variant_metrics(o2, "public_metrics"),
            "controlled": _oasdiff_variant_metrics(o2, "controlled_metrics"),
            "remaining_mismatches": [
                "private_spec_a-remove-query-param -> unknown",
                "private_spec_a-require-security -> non_breaking",
                "private_spec_a-description-only -> unknown",
                "private_spec_b-description-only -> unknown",
            ],
        },
        "O3_eval_compat_v2": {
            "public": _oasdiff_variant_metrics(o3, "public_metrics"),
            "controlled": _oasdiff_variant_metrics(o3, "controlled_metrics"),
            "eval_compat_v1_controlled_unknown_rate": v1_o3.get("unknown_rate"),
            "note": (
                "eval.compat.v2 is evaluation-only. Production ADR 0021 mapping "
                "in classify.py is unchanged."
            ),
        },
        "O4_structural": {
            "public": _oasdiff_variant_metrics(o4, "public_metrics"),
            "controlled": _oasdiff_variant_metrics(o4, "controlled_metrics"),
        },
        "O5_rag_without_oasdiff": {
            "api_compatibility": o5.get("api_compatibility"),
            "reason": o5.get("reason"),
        },
        "normalization": current.get("normalization"),
        "swagger2_diagnostic": current.get("swagger2_diagnostic"),
        "cpu_seconds": current.get("cpu_seconds"),
        "max_rss_mb": current.get("max_rss_mb"),
        "note": (
            "Controlled mutations are not genuine historical API revisions. "
            "Independently invalid public specifications remain fail-closed; "
            "validation was not weakened."
        ),
    }


def _t61u_architecture_matrix() -> dict[str, Any]:
    """Return separate Graphify and oasdiff architecture decisions.

    Returns:
        dict[str, Any]: Decision matrix with minimum architecture and blockers.
    """
    g1 = _t61u_variant_row("g1")
    g3 = _t61u_variant_row("g3")
    g6 = _t61u_variant_row("g6")
    t143u = _t143u_summary() or {}
    scores = t143u.get("graphify_held_out_scores") or {}
    native = scores.get("native_graphify") or {}
    g7 = scores.get("improved_g7") or {}
    lexical = scores.get("native_kernector_lexical") or {}
    graphify_benefits = (
        f"G1 held-out retrieval P {_pct(g1.get('held_out_retrieval_precision'))} "
        f"R {_pct(g1.get('held_out_retrieval_recall'))} "
        f"F1 {_pct(g1.get('held_out_retrieval_f1'))}. "
        f"G3 held-out selected F1 {_pct(g3.get('held_out_selected_f1'))} is "
        "the best non-diagnostic Graphify selected-evidence score. "
        f"Cross-repository recall is {_pct(g3.get('cross_repository_recall'))} "
        "except G2."
    )
    if t143u:
        graphify_benefits = (
            "t143u current held-out file-retrieval: "
            f"native Graphify F1={_na(native.get('f1'))}; "
            f"improved G7 F1={_na(g7.get('f1'))}; "
            f"native Kernector lexical F1={_na(lexical.get('f1'))}. "
            "Graphify file-retrieval F1 is not Change Impact F1. "
            "Historical t61u comparison: " + graphify_benefits
        )
    return {
        "acceptance_status": "INCONCLUSIVE",
        "combined_architecture_decision": (
            t143u.get("combined_architecture_decision") or "DEFER"
            if t143u
            else "INCONCLUSIVE"
        ),
        "minimum_architecture": (
            "Retain existing RAG (Config A). Keep oasdiff evaluation-only until "
            "owner-approved ADR 0021 amendment and valid revision pairs exist. "
            "Do not implement production Graphify under #731."
        ),
        "graphify": {
            "decision": "DEFER",
            "historical_dashboard_marker": "Architecture decision: IMPROVE.",
            "measured_benefits": graphify_benefits,
            "limitations": (
                (
                    "Historical t61u/t137u Graphify limitations follow. "
                    if t143u
                    else ""
                )
                + f"Held-out G1 retrieval precision remains "
                f"{_pct(g1.get('held_out_retrieval_precision'))}. Graphify-primary "
                "exploratory impacts remain 0. "
                + (
                    "t137u post-merge DeepSeek Config C produced 0 impacts on "
                    "30/30 cases without silent RAG fallback. Native Graphify "
                    "DeepSeek via OpenRouter is NOT_SUPPORTED. Official native "
                    "Graphify backend is Ollama qwen2.5-coder:7b."
                    if _t137u_summary()
                    else (
                        "t103u DeepSeek Config C produced 0 impacts on 30/30 cases "
                        "without silent RAG fallback. Native Graphify DeepSeek via "
                        "OpenRouter is NOT_SUPPORTED."
                        if _t103u_summary()
                        else (
                            "t81u A/B/C/H1/H2 LLM reruns are blocked because OpenRouter "
                            "chat for the frozen model returned HTTP 403 Terms of Service."
                            if _t81u_summary()
                            else (
                                "Downstream Graphify value on A/B/C/H1/H2 was not rerun "
                                "because OPENROUTER_API_KEY is unset."
                            )
                        )
                    )
                )
            ),
            "simpler_alternative": (
                f"G6 held-out selected F1 {_pct(g6.get('held_out_selected_f1'))} is "
                f"below G3 {_pct(g3.get('held_out_selected_f1'))}, so deterministic "
                "extraction is not equivalent on selected evidence."
            ),
            "costs": (
                f"G3 held-out mean latency {_na(g3.get('held_out_retrieval_mean_elapsed_ms'))} "
                f"ms versus G6 {_na(g6.get('held_out_retrieval_mean_elapsed_ms'))} ms. "
                "Graph storage remains evaluation-only across ShopNova/ERPNext/Frappe graphs."
            ),
            "evidence_quality": "Diagnostic single-author labels; dual review unavailable.",
            "risks": "False-positive retrieval volume can crowd context if used as primary evidence.",
            "production_scope": "None. ADR 0022 remains Proposed. Evaluation-only adapter stays in the spike.",
            "t76u_investigation": (
                "t76u native GV1/GV2 and entity-aware GV4 scored below current "
                "Kernector GV3. Required-edge coverage is 5/11. Graphify stays "
                "DEFER after the native-workflow investigation. Acceptance remains "
                "INCONCLUSIVE."
            ),
            "t81u_validation": (
                _t81u_previous_versus_current()
                or "t81u remaining Graphify validation artifacts are not yet classified."
            ),
        },
        "oasdiff": {
            "decision": "IMPROVE",
            "historical_dashboard_marker": "Architecture decision: REASSESS.",
            "measured_benefits": (
                "Current evaluation-side overlay is recorded on the t143u "
                "controlled-mutation rescore. Historical t61u O3 28/28 and "
                "invalid-inclusive public 5/5 stay in History only. Production "
                "ADR 0021 mapping remains unchanged."
            ),
            "limitations": (
                "Product ingest remains 1/5 public pairs because seven "
                "specifications are independently invalid. Production mapper "
                "still follows Accepted ADR 0021."
            ),
            "simpler_alternative": (
                "O4 structural comparison matches O3 on these labeled pairs and "
                "does not prove production replacement without owner review."
            ),
            "costs": "Pinned docker oasdiff latency is sub-second per pair on the measured diagnostic set.",
            "evidence_quality": "Controlled labels are independent of engine predictions; public labels were frozen before scoring.",
            "risks": "Mapping engine severity to breaking/non-breaking would misclassify INFO path removals.",
            "production_scope": (
                "Do not change classify.py without owner approval. Proposed "
                "eval.compat.v2 stays evaluation-only."
            ),
        },
    }


def _t61u_ground_truth_evaluation() -> dict[str, Any]:
    """Return ground-truth freeze status without simulated reviewers.

    Returns:
        dict[str, Any]: Owner-approval and dual-review status.
    """
    status = _rca_json("t81u_ground_truth_status.json") or _rca_json(
        "t61u_ground_truth_status.json"
    )
    return status or {
        "acceptance_status": "INCONCLUSIVE",
        "note": "Ground-truth status artifact missing.",
    }


def _t61u_previous_versus_current() -> str:
    """Compare known baseline diagnostics with current t61u measurements.

    Returns:
        str: Previous-versus-current diagnostic summary.
    """
    g1 = _t61u_variant_row("g1")
    g3 = _t61u_variant_row("g3")
    o2 = (_rca_json("t61u_oasdiff_variants.json").get("O2") or {}).get(
        "controlled_metrics"
    ) or {}
    o3 = (_rca_json("t61u_oasdiff_variants.json").get("O3") or {}).get(
        "controlled_metrics"
    ) or {}
    return (
        "Previous Graphify baseline: retrieval P 2.78% R 79.55% F1 5.37%, "
        "FP 2447, mean hits 161, Graphify-primary impacts 0. "
        f"Current G1 reproduced P={_pct(g1.get('retrieval_precision'))} "
        f"R={_pct(g1.get('retrieval_recall'))} F1={_pct(g1.get('retrieval_f1'))} "
        f"FP={g1.get('retrieval_fp')} mean_hits={g1.get('mean_hit_count')}. "
        f"Current best non-diagnostic Graphify G3 P={_pct(g3.get('retrieval_precision'))} "
        f"R={_pct(g3.get('retrieval_recall'))} F1={_pct(g3.get('retrieval_f1'))} "
        f"selected F1={_pct(g3.get('selected_f1'))} mean_hits={g3.get('mean_hit_count')}. "
        "Historical t137u exact oasdiff classification was 24/28. "
        "Historical t137u binary breaking-change accuracy was 26/28. "
        "Historical t137u binary breaking-change F1 was 90.91%. "
        f"Historical t61u O2 controlled accuracy={o2.get('accuracy')} unknown_rate="
        f"{o2.get('unknown_rate')}. Historical t61u O3 eval.compat.v2 controlled "
        f"accuracy={o3.get('accuracy')} unknown_rate={o3.get('unknown_rate')}. "
        "Config A citation validity 98.36% and Config B 100% remain historical "
        "exploratory citation scores, not impact-detection accuracy. "
        + _t76u_previous_versus_current()
        + " Acceptance P/R/F1 and CI95 stay null."
    )


def _t76u_previous_versus_current() -> str:
    """Compare t61u Graphify retrieval with t76u native-workflow experiments.

    Returns:
        str: Previous-versus-current t76u diagnostic summary.
    """
    summary = _t76u_summary()
    if not summary:
        return ""
    f1 = summary.get("held_out_retrieval_f1") or {}
    coverage = summary.get("construction_coverage") or {}
    return (
        "t76u native Graphify GV1 held-out F1="
        f"{_na(f1.get('GV1'))}; GV2 F1={_na(f1.get('GV2'))}; "
        f"current Kernector GV3 F1={_na(f1.get('GV3'))} matches historical G1. "
        f"GV4 F1={_na(f1.get('GV4'))}; GV5 F1={_na(f1.get('GV5'))}; "
        f"GV6 F1={_na(f1.get('GV6'))} is a ShopNova-only scope artifact; "
        f"GV9 F1={_na(f1.get('GV9'))}. "
        f"Required-edge coverage={_na(coverage.get('required_edge_coverage'))}. "
        "t76u Graphify decision remains DEFER; acceptance remains INCONCLUSIVE."
        + _t81u_previous_versus_current()
    )


def _t81u_summary() -> dict[str, Any]:
    """Load the persisted t81u remaining-validation summary.

    Returns:
        dict[str, Any]: Summary payload, or an empty dict when missing.
    """
    return _rca_json("t81u_summary.json")


def _t103u_summary() -> dict[str, Any]:
    """Load the persisted t103u DeepSeek rerun summary.

    Returns:
        dict[str, Any]: Summary payload, or an empty dict when missing.
    """
    return _rca_json("t103u_summary.json")


def _t137u_summary() -> dict[str, Any]:
    """Load the persisted post-merge t137u DeepSeek rerun summary.

    Returns:
        dict[str, Any]: Summary payload, or an empty dict when missing.
    """
    return _rca_json("t137u_summary.json")


def _t143u_summary() -> dict[str, Any]:
    """Load the persisted t143u targeted-improvement summary.

    Returns:
        dict[str, Any]: Summary payload, or an empty dict when missing.
    """
    return _rca_json("t143u_summary.json")


def _t153u_summary() -> dict[str, Any]:
    """Load the persisted t153u evidence-contract diagnostic summary.

    Returns:
        dict[str, Any]: Summary payload, or an empty dict when missing.
    """
    return _rca_json("t153u_summary.json")


def _t137u_validation() -> dict[str, Any]:
    """Return compact post-merge t137u findings for the Graphify tab.

    Returns:
        dict[str, Any]: DeepSeek rerun scores, native Graphify, and blockers.
    """
    summary = _t137u_summary()
    llm = _rca_json("t137u_llm_scores.json")
    native = _rca_json("t137u_native_graphify.json")
    competitors = _rca_json("t137u_competitor_status.json")
    return {
        "run_label": "t137u",
        "benchmark_config_id": summary.get("benchmark_config_id"),
        "chat_model": summary.get("chat_model"),
        "historical_chat_model": summary.get("historical_chat_model"),
        "embedding_model": summary.get("embedding_model"),
        "provider": summary.get("provider"),
        "investigation_completed": summary.get("investigation_completed"),
        "acceptance_status": summary.get("acceptance_status") or "INCONCLUSIVE",
        "graphify_decision": summary.get("graphify_decision"),
        "oasdiff_decision": summary.get("oasdiff_decision"),
        "rag_decision": summary.get("rag_decision"),
        "combined_architecture_decision": summary.get(
            "combined_architecture_decision"
        ),
        "graphrag_approach": summary.get("graphrag_approach") or "INCONCLUSIVE",
        "gv7_status": summary.get("gv7_status"),
        "gv8_status": summary.get("gv8_status"),
        "gv1_status": summary.get("gv1_status"),
        "gv2_deepseek_openrouter": summary.get("gv2_deepseek_openrouter"),
        "native_graphify": native,
        "g1_g6_scores": {
            f"G{i}": (
                (_rca_json(f"t137u_g{i}_score.json") or {}).get("held_out_retrieval")
                or {}
            )
            for i in range(1, 7)
        },
        "oasdiff_historical_score": _rca_json("t137u_oasdiff_historical_score.json"),
        "oasdiff_identity_score": _rca_json("t137u_oasdiff_identity_score.json"),
        "oasdiff_controlled_score": _rca_json("t137u_oasdiff_controlled_score.json"),
        "llm_scores": {
            "GV7": (llm.get("GV7") or {}),
            "GV8": (llm.get("GV8") or {}),
            "configs": llm.get("configs") or {},
            "c_h2_fallback": llm.get("c_h2_fallback") or summary.get("c_h2_fallback"),
        },
        "competitors": competitors,
        "config_g_blocker": _rca_json("t137u_config_g_blocker.json"),
        "comparison": summary.get("comparison"),
        "citation_validation_weakened": False,
        "production_graphify_implemented": False,
        "remaining_blockers": summary.get("remaining_blockers"),
        "recommendation_note": summary.get("recommendation_note"),
        "acceptance_grade": False,
    }


def _t103u_validation() -> dict[str, Any]:
    """Return compact t103u DeepSeek findings for the Graphify tab.

    Returns:
        dict[str, Any]: DeepSeek rerun scores, native limitation, and blockers.
    """
    summary = _t103u_summary()
    llm = _rca_json("t103u_llm_scores.json")
    native = _rca_json("t103u_native_graphify.json")
    mapping = _rca_json("t103u_code_dependency_mapping.json")
    return {
        "run_label": "t103u",
        "benchmark_config_id": summary.get("benchmark_config_id"),
        "chat_model": summary.get("chat_model"),
        "historical_chat_model": summary.get("historical_chat_model"),
        "embedding_model": summary.get("embedding_model"),
        "provider": summary.get("provider"),
        "investigation_completed": summary.get("investigation_completed"),
        "acceptance_status": summary.get("acceptance_status") or "INCONCLUSIVE",
        "graphify_decision": summary.get("graphify_decision"),
        "oasdiff_decision": summary.get("oasdiff_decision"),
        "graphrag_approach": summary.get("graphrag_approach") or "INCONCLUSIVE",
        "gv7_status": summary.get("gv7_status"),
        "gv8_status": summary.get("gv8_status"),
        "gv1_status": summary.get("gv1_status"),
        "gv2_deepseek_openrouter": summary.get("gv2_deepseek_openrouter")
        or native.get("gv2_deepseek_openrouter"),
        "native_graphify": native,
        "llm_scores": {
            "GV7": (llm.get("GV7") or {}),
            "GV8": (llm.get("GV8") or {}),
            "configs": llm.get("configs") or {},
            "c_h2_fallback": llm.get("c_h2_fallback") or summary.get("c_h2_fallback"),
        },
        "code_dependency_mapping": mapping,
        "comparison": summary.get("comparison"),
        "citation_validation_weakened": False,
        "production_graphify_implemented": False,
        "remaining_blockers": summary.get("remaining_blockers"),
        "recommendation_note": summary.get("recommendation_note"),
        "acceptance_grade": False,
    }


def _t81u_validation() -> dict[str, Any]:
    """Return compact t81u remaining-validation findings for the Graphify tab.

    Returns:
        dict[str, Any]: AST versus semantic coverage, native-agent scores,
        evidence-mapping status, LLM rerun status, and remaining blockers.
    """
    summary = _t81u_summary()
    construction = _rca_json("t81u_construction_validation.json")
    native = _rca_json("t81u_documented_native_agent_score.json")
    native_rel = _rca_json("t81u_documented_native_agent_relationship_score.json")
    llm = _rca_json("t81u_llm_scores.json")
    mapping = _rca_json("t81u_code_dependency_mapping.json")
    erp = _rca_json("t81u_erpnext_frappe_semantic.json")
    providers = _rca_json("t81u_provider_audit.json")
    held_native = (native.get("held_out_retrieval") or {}) if native else {}
    held_rel = (native_rel.get("held_out_retrieval") or {}) if native_rel else {}
    remaining_blockers = list((summary or {}).get("remaining_blockers") or [])
    if _t103u_summary():
        remaining_blockers = [
            (
                f"Historical t81u blocker resolved for the current DeepSeek run: {item}"
                if "403" in str(item) or "GV7/GV8 LLM reruns incomplete" in str(item)
                else f"Historical t81u blocker: {item}"
            )
            for item in remaining_blockers
        ]
    return {
        "run_label": "t81u",
        "investigation_completed": (summary or {}).get("investigation_completed"),
        "acceptance_status": (summary or {}).get("acceptance_status") or "INCONCLUSIVE",
        "graphify_decision": (summary or {}).get("graphify_decision"),
        "graphrag_approach": (summary or {}).get("graphrag_approach") or "INCONCLUSIVE",
        "semantic_supported": construction.get("semantic_supported"),
        "semantic_scope": construction.get("semantic_scope"),
        "code_extraction": construction.get("code_extraction"),
        "ast_coverage": construction.get("ast_coverage"),
        "semantic_coverage": construction.get("semantic_coverage"),
        "previous_required_edge_coverage": construction.get(
            "previous_required_edge_coverage"
        )
        or 0.4545,
        "semantic_recovered_required_edges": construction.get(
            "semantic_recovered_required_edges"
        ),
        "still_missing_required_edges": construction.get("still_missing_required_edges"),
        "shopnova_ast": construction.get("shopnova_ast"),
        "shopnova_semantic": construction.get("shopnova_semantic"),
        "erpnext_frappe_semantic": erp or construction.get("erpnext_frappe_semantic"),
        "documented_native_agent_held_out": held_native,
        "documented_native_agent_relationship_held_out": held_rel,
        "gv2_was_complete_documented_workflow": False,
        "t76u_held_out_retrieval_f1": (summary or {}).get("t76u_held_out_retrieval_f1"),
        "evidence_mapping_evaluation_only": (summary or {}).get(
            "evidence_mapping_evaluation_only"
        ),
        "code_dependency_mapping": mapping,
        "citation_validation_weakened": False,
        "production_graphify_implemented": False,
        "llm_scores": {
            "GV7": (llm.get("GV7") or {}),
            "GV8": (llm.get("GV8") or {}),
            "configs": llm.get("configs") or {},
            "c_h2_fallback": llm.get("c_h2_fallback"),
        },
        "providers": {
            "openrouter_resolved": providers.get("openrouter_resolved"),
            "chat_model": providers.get("chat_model"),
            "embedding_model": providers.get("embedding_model"),
            "openrouter_chat_http": providers.get("openrouter_chat_http"),
            "openrouter_embedding_http": providers.get("openrouter_embedding_http"),
            "graphify_openrouter_backend": providers.get("graphify_openrouter_backend"),
        },
        "remaining_blockers": remaining_blockers,
        "recommendation_note": (summary or {}).get("recommendation_note"),
        "acceptance_grade": False,
    }


def _t81u_previous_versus_current() -> str:
    """Compare t76u coverage with t81u semantic and native-agent measurements.

    Returns:
        str: t81u previous-versus-current diagnostic summary.
    """
    summary = _t81u_summary()
    if not summary:
        return ""
    return (
        " t81u semantic required-edge coverage="
        f"{_na(summary.get('semantic_required_edge_coverage'))} versus previous "
        f"{_na(summary.get('previous_required_edge_coverage'))}. "
        f"Documented native-agent held-out F1="
        f"{_na(summary.get('documented_native_agent_held_out_f1'))}; "
        f"relationship F1="
        f"{_na(summary.get('documented_native_agent_relationship_f1'))}. "
        f"t81u Graphify decision: {summary.get('graphify_decision')}. "
        f"Acceptance remains {summary.get('acceptance_status')}."
        + _t103u_previous_versus_current()
        + _t137u_previous_versus_current()
    )


def _t103u_previous_versus_current() -> str:
    """Compare t81u blocked LLM reruns with t103u DeepSeek measurements.

    Returns:
        str: t103u previous-versus-current diagnostic summary.
    """
    summary = _t103u_summary()
    if not summary:
        return ""
    comparison = summary.get("comparison") or {}
    return (
        " t103u DeepSeek chat_model="
        f"{summary.get('chat_model')}; historical GPT-5-mini remains archived. "
        f"Config A held-out retrieval F1="
        f"{_na(comparison.get('config_a_held_out_retrieval_f1'))} "
        f"(catalog identifiers, not code files); impacts="
        f"{_na(comparison.get('config_a_total_impacts'))}. "
        f"Config B held-out retrieval F1="
        f"{_na(comparison.get('config_b_held_out_retrieval_f1'))}; impacts="
        f"{_na(comparison.get('config_b_total_impacts'))}. "
        f"Config C held-out retrieval F1="
        f"{_na(comparison.get('config_c_held_out_retrieval_f1'))}; impacts="
        f"{_na(comparison.get('config_c_total_impacts'))}; "
        f"silent RAG fallback={_na(comparison.get('config_c_silent_rag_fallback'))}. "
        f"Native Graphify GV1 held-out F1="
        f"{_na(comparison.get('native_graphify_gv1_held_out_retrieval_f1'))}. "
        f"GV2 DeepSeek-via-OpenRouter="
        f"{summary.get('gv2_deepseek_openrouter')}. "
        f"t103u Graphify decision: {summary.get('graphify_decision')}. "
        f"oasdiff decision: {summary.get('oasdiff_decision')}. "
        f"Acceptance remains {summary.get('acceptance_status')}."
    )


def _t137u_previous_versus_current() -> str:
    """Compare t103u DeepSeek reruns with the post-merge t137u measurements.

    Returns:
        str: t137u previous-versus-current diagnostic summary.
    """
    summary = _t137u_summary()
    if not summary:
        return ""
    comparison = summary.get("comparison") or {}
    return (
        " t137u post-merge DeepSeek chat_model="
        f"{summary.get('chat_model')}; embeddings="
        f"{summary.get('embedding_model')}. "
        f"Config A held-out retrieval F1="
        f"{_na(comparison.get('config_a_held_out_retrieval_f1'))} "
        f"(catalog identifiers, not code files); impacts="
        f"{_na(comparison.get('config_a_total_impacts'))}. "
        f"Config B held-out retrieval F1="
        f"{_na(comparison.get('config_b_held_out_retrieval_f1'))}; impacts="
        f"{_na(comparison.get('config_b_total_impacts'))}; "
        f"mean Graphify hits="
        f"{_na(comparison.get('config_b_mean_graphify_hits'))}. "
        f"Config C held-out retrieval F1="
        f"{_na(comparison.get('config_c_held_out_retrieval_f1'))}; impacts="
        f"{_na(comparison.get('config_c_total_impacts'))}; "
        f"silent RAG fallback={_na(comparison.get('config_c_silent_rag_fallback'))}. "
        f"Config E successful cases="
        f"{_na(comparison.get('config_e_successful_cases'))}. "
        f"Config H1 successful cases="
        f"{_na(comparison.get('config_h1_successful_cases'))}. "
        f"Config H2 impacts="
        f"{_na(comparison.get('config_h2_total_impacts'))}; "
        f"silent RAG fallback={_na(comparison.get('config_h2_silent_rag_fallback'))}. "
        f"Native Graphify GV1 held-out F1="
        f"{_na(comparison.get('native_graphify_gv1_held_out_retrieval_f1'))}. "
        f"GV2 DeepSeek-via-OpenRouter="
        f"{summary.get('gv2_deepseek_openrouter')}. "
        f"t137u Graphify decision: {summary.get('graphify_decision')}. "
        f"oasdiff decision: {summary.get('oasdiff_decision')}. "
        f"Acceptance remains {summary.get('acceptance_status')}."
    )


def _t137u_rca_appendix() -> str:
    """Summarize the post-merge t137u DeepSeek reruns for RCA text.

    Returns:
        str: RCA appendix, or an empty string when t137u artifacts are missing.
    """
    summary = _t137u_summary()
    if not summary:
        return ""
    comparison = summary.get("comparison") or {}
    return "\n".join(
        [
            "",
            "t137u post-merge DeepSeek OpenRouter rerun:",
            f"Chat model {summary.get('chat_model')}; embeddings "
            f"{summary.get('embedding_model')}. Historical GPT-5-mini and t103u "
            "DeepSeek results remain archived.",
            f"GV7 status={summary.get('gv7_status')}; "
            f"GV8 status={summary.get('gv8_status')}.",
            f"Config A exploratory impacts="
            f"{_na(comparison.get('config_a_total_impacts'))}; "
            f"held-out retrieval F1="
            f"{_na(comparison.get('config_a_held_out_retrieval_f1'))} because "
            "Normal RAG unique files are catalog identifiers, not code paths.",
            f"Config B exploratory impacts="
            f"{_na(comparison.get('config_b_total_impacts'))}; "
            f"held-out retrieval F1="
            f"{_na(comparison.get('config_b_held_out_retrieval_f1'))}; "
            f"mean Graphify hits="
            f"{_na(comparison.get('config_b_mean_graphify_hits'))}.",
            f"Config C exploratory impacts="
            f"{_na(comparison.get('config_c_total_impacts'))}; "
            f"silent RAG fallback="
            f"{_na(comparison.get('config_c_silent_rag_fallback'))}.",
            f"Config E successful cases="
            f"{_na(comparison.get('config_e_successful_cases'))}; impacts="
            f"{_na(comparison.get('config_e_total_impacts'))}.",
            f"Config H1 successful cases="
            f"{_na(comparison.get('config_h1_successful_cases'))}; impacts="
            f"{_na(comparison.get('config_h1_total_impacts'))}.",
            f"Config H2 successful cases="
            f"{_na(comparison.get('config_h2_successful_cases'))}; impacts="
            f"{_na(comparison.get('config_h2_total_impacts'))}; findings="
            f"{_na(comparison.get('config_h2_finding_count_total'))}; "
            f"silent RAG fallback="
            f"{_na(comparison.get('config_h2_silent_rag_fallback'))}.",
            f"Native Graphify DeepSeek-via-OpenRouter="
            f"{summary.get('gv2_deepseek_openrouter')}. "
            "Official native Graphify backend is Ollama qwen2.5-coder:7b. "
            "ShopNova code-only extract MEASURED 173 nodes / 237 edges; "
            "official qwen semantic extract MEASURED 179 nodes / 241 edges "
            "with hooks.py edges 0 and JS-to-Python edges 0. "
            "ShopNova SNChannelMetric inherits a stub Document with empty "
            "source; merged graphs have no directed path to "
            "frappe/model/document.py. Native MCP stdio MEASURED. "
            "Official ERPNext qwen extract MEASURED 38047 nodes / 105289 edges "
            "with erpnext/hooks.py degree 0, JS-to-Python edges 0, and 463/496 "
            "semantic files producing no nodes after NUM_CTX truncation. "
            "Native ERPNext MCP query/affected/get_node MEASURED the same "
            "hooks.py isolation. Official Frappe qwen extract MEASURED 53426 "
            "nodes / 133237 edges; code-only extract MEASURED 53334 nodes / "
            "133237 edges. Native Frappe CLI and MCP resolve Document at "
            "frappe/model/document.py:422. frappe/hooks.py Degree 5 remains "
            "import/test/rationale edges, not hook-registry fan-out. Official "
            "extracts record 0 JS/TS-to-Python edges; the 6 prior "
            "frappe_source edges bind python-socketio imports to socketio.js "
            "and TypeScript JSON imports to .py files. Semantic qwen extract "
            "added 92 nodes and 0 edges over code-only after truncation. "
            "Native GraphRAG remains NOT_SUPPORTED_AS_CLI_COMMAND.",
            "Retrieval quality is reported separately from impact prediction. "
            "Acceptance P/R/F1 stay null.",
            f"t137u Graphify decision: {summary.get('graphify_decision')}. "
            f"oasdiff decision: {summary.get('oasdiff_decision')}. "
            f"RAG decision: {summary.get('rag_decision')}. "
            f"Combined architecture: {summary.get('combined_architecture_decision')}. "
            f"GraphRAG approach: {summary.get('graphrag_approach')}. "
            f"Acceptance remains {summary.get('acceptance_status')}.",
            str(summary.get("recommendation_note") or ""),
        ]
    )


def _t61u_oasdiff_classification_improvements() -> str:
    """Summarize evaluation-only oasdiff classification improvements.

    Returns:
        str: O2 versus O3 classification comparison and remaining production gap.
    """
    current = _rca_json("t61u_oasdiff_variants.json")
    historical = _rca_json("t61u_oasdiff_variants_eval_compat_v1.json")
    o2 = (current.get("O2") or {}).get("controlled_metrics") or {}
    o3 = (current.get("O3") or {}).get("controlled_metrics") or {}
    o3_public = (current.get("O3") or {}).get("public_metrics") or {}
    v1 = (historical.get("O3") or {}).get("controlled_metrics") or {}
    return (
        "Production mapper remains ADR 0021: WARN without ERR maps to unknown, "
        "and INFO-only results can map to non_breaking. "
        f"Current O2 controlled accuracy={o2.get('accuracy')} "
        f"unknown_rate={o2.get('unknown_rate')} F1={o2.get('f1')}. "
        "Remaining O2 mismatches: query-parameter removal -> unknown, "
        "authentication requirement introduction -> non_breaking, "
        "description-only A/B -> unknown. "
        f"eval.compat.v1 O3 controlled unknown_rate={v1.get('unknown_rate')}. "
        f"eval.compat.v2 O3 public accuracy={o3_public.get('accuracy')} "
        f"controlled accuracy={o3.get('accuracy')} unknown_rate="
        f"{o3.get('unknown_rate')} F1={o3.get('f1')}. "
        "Engine severity is provenance only. eval.compat.v2 is evaluation-only "
        "and does not change classify.py."
    )


def _t61u_config_rerun_status(runs: dict[str, dict[str, dict[str, Any]]]) -> dict[str, Any]:
    """Return A/B/C/D/E/H1/H2 rerun status and historical exploratory scores.

    Args:
        runs (dict[str, dict[str, dict[str, Any]]]): Loaded run artifacts.

    Returns:
        dict[str, Any]: Per-config measurement status with LLM blocker.
    """
    summary = _rca_json("t61u_summary.json")
    rows = []
    for cid in ("A", "B", "C", "D", "E", "H1", "H2"):
        payload = _exploratory_run(runs, cid)
        rows.append(
            {
                "config": cid,
                "measured": payload.get("measured"),
                "sample_size": payload.get("sample_size"),
                "label": payload.get("label") or payload.get("status"),
                "latency_p50_ms": payload.get("latency_p50_ms"),
                "finding_count": payload.get("finding_count"),
                "impacts": _impact_total(payload) if payload else None,
                "claim_citation_valid": payload.get("claim_citation_valid"),
                "claim_citation_total": payload.get("claim_citation_total"),
                "precision": None,
                "recall": None,
                "f1": None,
                "rerun_status": (
                    "config_d_runtime_rerun"
                    if cid == "D"
                    else _t81u_config_rerun_status(cid)
                    if cid in {"A", "B", "C", "E", "H1", "H2"}
                    else "not_rerun"
                ),
            }
        )
    return {
        "best_graphify_variant_for_config_b": summary.get(
            "best_graphify_variant_excluding_g2_diagnostic"
        ),
        "llm_rerun": (_t81u_summary() or summary).get("llm_rerun") or summary.get("llm_rerun"),
        "rows": rows,
        "note": (
            "Config D runtime fixture was rerun. "
            + (
                "t103u reran A/B/C/E/H1/H2 with frozen "
                "deepseek/deepseek-v4.1-flash via OpenRouter. Config C and H2 "
                "stayed Graphify-only with no silent RAG fallback. Historical "
                "GPT-5-mini overlays remain archived."
                if _t103u_summary()
                else (
                    "t81u A/B/C/H1/H2 LLM reruns are blocked because OpenRouter "
                    "chat for frozen openai/gpt-5-mini returned HTTP 403 Terms of "
                    "Service. Authenticated key and embeddings succeed."
                    if _t81u_summary()
                    else (
                        "A/B/C/E/H1/H2 LLM reruns are blocked because "
                        "OPENROUTER_API_KEY is unset."
                    )
                )
            )
            + " Historical exploratory A/B/C/E/H1/H2 scores are preserved. "
            "Acceptance P/R/F1 stay null. Fixture-only D/E/H results stay "
            "separate from dataset benchmarks."
        ),
    }


def _t81u_config_rerun_status(cid: str) -> str:
    """Return the current LLM rerun status for one configuration.

    Args:
        cid (str): Configuration identifier.

    Returns:
        str: Measured or blocked rerun status.
    """
    t103u = _rca_json("t103u_llm_scores.json")
    t103u_row = ((t103u.get("configs") or {}).get(cid) or {})
    if str(t103u_row.get("status") or "") == "MEASURED":
        return "t103u_measured"
    llm = _rca_json("t81u_llm_scores.json")
    row = ((llm.get("configs") or {}).get(cid) or {})
    status = str(row.get("status") or "")
    if status == "MEASURED":
        return "t81u_measured"
    if status == "BLOCKED_PROVIDER":
        return "blocked_openrouter_chat_tos"
    if _t81u_summary():
        return "blocked_openrouter_chat_tos"
    return "blocked_missing_openrouter"


def _t61u_diagnostic_prf() -> dict[str, Any]:
    """Return diagnostic P/R/F1 while keeping acceptance CIs null.

    Returns:
        dict[str, Any]: Graphify variant rows plus oasdiff classification scores.
    """
    variants = _t61u_variant_comparison()
    oasdiff = _t61u_oasdiff_comparison()
    return {
        "acceptance_precision": None,
        "acceptance_recall": None,
        "acceptance_f1": None,
        "acceptance_ci95": None,
        "code_dependency_variants": variants.get("rows"),
        "api_compatibility": {
            "O1_public_raw": oasdiff["O1_native_cli"][
                "public_raw_detection_as_breaking_proxy"
            ],
            "O2_controlled": oasdiff["O2_current_kernector"]["controlled"],
            "O3_controlled": oasdiff["O3_eval_compat_v2"]["controlled"],
            "O4_controlled": oasdiff["O4_structural"]["controlled"],
        },
        "note": (
            "These diagnostic scores are not acceptance-grade. Confidence "
            "intervals require frozen dual-reviewed ground truth."
        ),
    }


def _t61u_resource_consumption() -> dict[str, Any]:
    """Return Graphify and oasdiff latency and resource measurements.

    Returns:
        dict[str, Any]: Per-variant CPU, RSS, storage, and query latency.
    """
    graphify = _rca_json("t61u_graphify_resources.json")
    oasdiff = _rca_json("t61u_oasdiff_variants.json")
    rows = []
    for variant in ("G1", "G2", "G3", "G4", "G5", "G6"):
        resources = graphify.get(variant) or {}
        score = _t61u_variant_row(variant.lower())
        rows.append(
            {
                "variant": variant,
                "mean_query_ms": score.get("mean_elapsed_ms"),
                "cpu_seconds": resources.get("cpu_seconds"),
                "max_rss_mb": resources.get("max_rss_mb"),
                "wall_ms": resources.get("wall_ms"),
                "indexing_elapsed_ms": resources.get("indexing_elapsed_ms"),
                "indexed_file_count": resources.get("indexed_file_count"),
                "indexed_storage_bytes": resources.get("indexed_storage_bytes"),
                "graph_storage_bytes": resources.get("graph_storage_bytes"),
            }
        )
    return {
        "graphify": rows,
        "oasdiff_cpu_seconds": oasdiff.get("cpu_seconds"),
        "oasdiff_max_rss_mb": oasdiff.get("max_rss_mb"),
        "note": "Missing Graphify indexing metrics render as N/A rather than zero.",
    }


def _t61u_failure_analysis() -> dict[str, Any]:
    """Return remaining diagnostic failures without query or spec bodies.

    Returns:
        dict[str, Any]: Graphify remaining misses and oasdiff ingest failures.
    """
    g6 = _rca_json("t61u_g6_score.json")
    oasdiff = _rca_json("t61u_oasdiff_variants.json")
    remaining = []
    for case in ((g6.get("relationships") or {}).get("remaining_misses") or []):
        remaining.append(
            {
                "case_id": case.get("case_id"),
                "missing": case.get("missing") or [],
            }
        )
    return {
        "graphify_g6_remaining_misses": remaining,
        "oasdiff_o2_mismatches": [
            "private_spec_a-remove-query-param -> unknown",
            "private_spec_a-require-security -> non_breaking",
            "private_spec_a-description-only -> unknown",
            "private_spec_b-description-only -> unknown",
        ],
        "independently_invalid_specs": (
            (oasdiff.get("normalization") or {}).get("independently_invalid") or []
        ),
        "llm_rerun": _rca_json("t61u_summary.json").get("llm_rerun"),
        "note": (
            "Remaining Graphify misses mix query formulation, extraction, and "
            "window ranking. Independently invalid OpenAPI documents stay "
            "fail-closed and are not treated as Kernector defects."
        ),
    }


def _artifact_path(name: str) -> Path:
    """Return the canonical nested path for a generated #733 artifact."""
    return OUT / ARTIFACT_RELPATHS.get(name, name)


def _readme_text() -> str:
    """Return the canonical #733 reporting README."""
    return (
        "# #733 comparative benchmark reports\n\n"
        "Canonical dashboard: `comparative_dashboard.html`.\n\n"
        "The active t270u owner-review dashboard is `comparative_dashboard.html`. "
        "The native-agent supporting report is `native_agent_comparative_dashboard.html`. "
        "Superseded snapshots, including `733-t270u-prearchive-20270101T234103Z`, "
        "live under `history/previous_runs/`.\n\n"
        "## Directory structure\n\n"
        "```text\n"
        "733/\n"
        "├── README.md\n"
        "├── comparative_dashboard.html\n"
        "├── native_agent_comparative_dashboard.html\n"
        "├── results/\n"
        "├── analysis/\n"
        "├── validation/\n"
        "├── rca/\n"
        "├── runs/\n"
        "└── history/\n"
        "```\n\n"
        "The `733/` root contains this README, the canonical comparative dashboard, "
        "and the native-agent comparative dashboard. Historical #733 snapshots live "
        "under `history/previous_runs/`. Historical #734 reports live under "
        "`history/734/`. Verification screenshots live under `history/screenshots/`.\n\n"
        "## Report generation\n\n"
        "```bash\n"
        "uv run python data/eval/spikes/734/scripts/generate_733_report.py\n"
        "```\n\n"
        "`generate_733_report.py` is the only writer of the canonical dashboard. "
        "Report regeneration is independent of benchmark execution and consumes "
        "the latest completed execution artifacts.\n\n"
        "## Benchmark execution\n\n"
        "```bash\n"
        "uv run python data/eval/spikes/734/scripts/run_t61u_experiments.py --stage all\n"
        "```\n\n"
        "After every completed t61u summary, the runner regenerates this same "
        "dashboard. A report-generation failure fails the runner.\n\n"
        "t76u Graphify native-workflow investigation artifacts live under "
        "`rca/graphify/t76u_*.json`. Classify with:\n\n"
        "```bash\n"
        "uv run python data/eval/spikes/734/scripts/run_t76u_graphify_validation.py "
        "--stage classify\n"
        "```\n\n"
        "Then regenerate this same dashboard. t81u remaining Graphify validation "
        "artifacts live under `rca/graphify/t81u_*.json`. Classify with:\n\n"
        "```bash\n"
        "uv run python data/eval/spikes/734/scripts/run_t81u_graphify_validation.py "
        "--stage classify\n"
        "```\n\n"
        "t103u DeepSeek OpenRouter rerun artifacts live under `rca/graphify/t103u_*.json`. "
        "Score with:\n\n"
        "```bash\n"
        "uv run python data/eval/spikes/734/scripts/run_t103u_deepseek_benchmark.py\n"
        "uv run python data/eval/spikes/734/scripts/sanitize_733_overlays.py\n"
        "```\n\n"
        "Current Config A/B/C/E/H1/H2 overlays use frozen "
        "`deepseek/deepseek-v4.1-flash`. Historical GPT-5-mini results remain "
        "under `history/previous_runs/733-gpt5mini-historical-llm/`. Native "
        "Graphify DeepSeek-via-OpenRouter is NOT_SUPPORTED. Acceptance remains "
        "INCONCLUSIVE until owner hash approval and dual review.\n\n"
        "## Data sources\n\n"
        "- `results/current_results_manifest.json` — canonical current-run pointer\n"
        "- `results/benchmark_manifest.json` — configuration and dataset pins\n"
        "- `results/configuration_comparison.json` — configuration metrics\n"
        "- `rca/graphify/` and `rca/oasdiff/` — diagnostic experiment scores\n"
        "- `runs/exploratory/` — measured configuration artifacts\n"
        "- `data/eval/spikes/734/competitors/` — competitor registries\n"
        "- `history/previous_runs/` — preserved historical snapshots\n\n"
        "## Adding experiments and metrics\n\n"
        "Register new configurations, variants, datasets, competitors, or metrics "
        "in the existing manifests and RCA artifacts. The generator discovers "
        "those registries and updates the canonical 12-tab dashboard. Preserve "
        "`comparative_dashboard.html`. The native-agent extension report is "
        "`native_agent_comparative_dashboard.html`.\n\n"
        "Native-agent execution:\n\n"
        "```bash\n"
        "uv run python data/eval/spikes/734/scripts/"
        "run_t193u_native_agent_benchmark.py --stage all\n"
        "uv run python data/eval/spikes/734/scripts/"
        "generate_native_agent_report.py\n"
        "```\n\n"
        "Missing measurements stay N/A. Citation validity is not impact-detection "
        "accuracy. Diagnostic scores are not acceptance-grade evidence.\n"
    )


def _git_common_root() -> Path | None:
    """Return the primary checkout root when running from a linked worktree."""
    try:
        common = (
            subprocess.check_output(
                ["git", "rev-parse", "--git-common-dir"],
                cwd=REPO,
                stderr=subprocess.DEVNULL,
            )
            .decode()
            .strip()
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    common_path = Path(common)
    if not common_path.is_absolute():
        common_path = (REPO / common_path).resolve()
    return common_path.parent


def configure_out(path: Path) -> None:
    """Set the generator write destination.

    Args:
        path (Path): Directory that receives generated #733 artifacts.
    """
    global OUT
    OUT = path


def _local_private_meta_path() -> Path | None:
    """Return gitignored local private metadata when present."""
    env_raw = os.environ.get(PRIVATE_ENV, "").strip()
    if env_raw:
        candidate = Path(env_raw).expanduser() / "dataset_meta.json"
        if candidate.is_file():
            return candidate
    candidates = [PRIVATE_META]
    main_root = _git_common_root()
    if main_root is not None:
        candidates.append(
            main_root / "data" / "eval" / "private" / "oie-orange-v1" / "dataset_meta.json"
        )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _private_meta_path() -> Path | None:
    """Return committed allowlisted private metadata, then local metadata."""
    if COMMITTED_PRIVATE_META.is_file():
        return COMMITTED_PRIVATE_META
    return _local_private_meta_path()


def _allowlisted_private(meta: dict[str, Any]) -> dict[str, Any]:
    item_count = meta.get("item_count")
    if item_count is None:
        item_count = meta.get("ticket_count")
    payload = {
        "is_private": True,
        "corpus_sha256": meta.get("corpus_sha256"),
        "item_count": item_count,
        "integrity_status": meta.get("integrity_status"),
        "acceptance_status": "INCONCLUSIVE",
    }
    if set(payload) != set(ALLOWLIST):
        raise ReportGenerationError("private allowlist mismatch")
    return payload


def _load_run_artifacts() -> dict[str, dict[str, dict[str, Any]]]:
    """Load exploratory and acceptance run files, rejecting mixed modes."""
    loaded: dict[str, dict[str, dict[str, Any]]] = {
        "exploratory": {},
        "acceptance": {},
    }
    if not RUNS.is_dir():
        return loaded
    for mode in ("exploratory", "acceptance"):
        directory = RUNS / mode
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.json")):
            payload = _read_json(path)
            config = str(payload.get("config") or path.stem)
            if payload.get("mode") != mode:
                raise ReportGenerationError(
                    f"{path.name}: mode {payload.get('mode')!r} does not match "
                    f"directory {mode}"
                )
            if mode == "exploratory" and payload.get("acceptance_grade") is True:
                raise ReportGenerationError(
                    "exploratory run artifacts must not set acceptance_grade=true"
                )
            loaded[mode][config] = payload
    overlap = set(loaded["exploratory"]) & set(loaded["acceptance"])
    for config in overlap:
        if loaded["exploratory"][config].get("acceptance_grade") is True:
            raise ReportGenerationError(
                f"cannot mix exploratory and acceptance claims for {config}"
            )
    return loaded


def _apply_run_artifacts(
    comparison: dict[str, Any],
    runs: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Overlay measured exploratory fields; keep acceptance metrics null."""
    configs = comparison["configurations"]
    for config, payload in runs["exploratory"].items():
        if config not in configs:
            continue
        row = dict(configs[config])
        if payload.get("measured") is True:
            row["measured"] = True
            row["status"] = str(payload.get("status") or "EXPLORATORY")
            for field in (
                "sample_size",
                "latency_p50_ms",
                "latency_p95_ms",
                "cost_per_analysis_usd",
                "citation_accuracy",
            ):
                if field in payload:
                    row[field] = payload[field]
            # Exploratory runs never populate acceptance Precision/Recall/F1.
            row["precision"] = None
            row["recall"] = None
            row["f1"] = None
            row["ci95_precision"] = None
            row["ci95_recall"] = None
        configs[config] = row
    return comparison


def _null_metrics(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["measured"] = False
    for field in NULL_METRIC_FIELDS:
        if field == "sample_size":
            out[field] = 0 if row["id"] != "A" else 589
            if row["id"] == "A":
                out[field] = 589
            else:
                out[field] = 0
        else:
            out[field] = None
    return out


def _scan_privacy(text: str, label: str) -> None:
    for token in DENYLIST:
        if token in text:
            raise ReportGenerationError(f"privacy denylist hit in {label}: {token}")
    if "/Users/" in text:
        raise ReportGenerationError(f"absolute path leaked in {label}")


def _write_text(path: Path, text: str) -> None:
    payload = text if text.endswith("\n") else text + "\n"
    _scan_privacy(payload, path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")


def _write_json(path: Path, data: Any) -> None:
    _write_text(path, json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True))


def _heatmap(feature: dict[str, Any]) -> dict[str, Any]:
    """Build the full F1–F14 plus Kernector capability heatmap.

    Args:
        feature (dict[str, Any]): Authoritative competitor feature matrix.

    Returns:
        dict[str, Any]: Heatmap payload with 23 capability keys and Kernector.
    """
    capabilities = list(COMPETITOR_CAPABILITY_KEYS)
    competitors: list[dict[str, Any]] = []
    kernector = feature.get("kernector") or {}
    kernector_cells: dict[str, Any] = {}
    for cap in capabilities:
        cell = kernector.get(cap) or {}
        kernector_cells[cap] = {
            "status": cell.get("status") or "UNKNOWN",
            "evidence_kind": "documented",
            "notes": cell.get("notes"),
            "source_url": cell.get("source_url"),
        }
    competitors.append(
        {
            "id": "Kernector",
            "name": "Kernector",
            "official_url": None,
            "cells": kernector_cells,
        }
    )
    for cid in (f"F{i}" for i in range(1, 15)):
        entry = feature["competitors"][cid]
        cells = {}
        source_caps = entry.get("capabilities") or {}
        for cap in capabilities:
            cell = source_caps.get(cap) or {}
            status = cell.get("status") or "UNKNOWN"
            cells[cap] = {
                "status": status,
                "evidence_kind": "documented",
                "source_url": cell.get("source_url"),
                "notes": cell.get("notes") or cell.get("evidence_description"),
            }
        competitors.append(
            {
                "id": cid,
                "name": COMPETITOR_PRODUCT_NAMES.get(cid, entry.get("name", cid)),
                "official_url": entry.get("official_url"),
                "cells": cells,
            }
        )
    return {"capabilities": capabilities, "competitors": competitors}


def _configuration_overview() -> list[dict[str, Any]]:
    """Return reader-facing configuration cards for the dashboard overview.

    Returns:
        list[dict[str, Any]]: One overview record per configuration ID.
    """
    competitor_products = [COMPETITOR_PRODUCT_NAMES[f"F{i}"] for i in range(1, 15)]
    return [
        {
            "id": "A",
            "display_name": CONFIG_DISPLAY_NAMES["A"],
            "purpose": (
                "Establish the current Kernector baseline for planning-time "
                "change-impact analysis using the existing RAG pipeline, without "
                "Graphify or oasdiff."
            ),
            "technologies": [
                "Kernector assemble, retrieve, and ask pipeline",
                "Retrieval-Augmented Generation (RAG)",
                "Project relationship lookup",
            ],
            "how_it_works": (
                "Kernector retrieves project evidence and asks the model to "
                "identify likely impacts. This is the AI-only / existing RAG path."
            ),
            "difference_from_baseline": (
                "This configuration is the baseline. Every other Kernector "
                "configuration is compared against it."
            ),
            "capabilities_evaluated": [
                "Planning-time change impact",
                "Work-item, requirement, test, and documentation evidence",
                "Citation quality of retrieved evidence",
            ],
        },
        {
            "id": "B",
            "display_name": CONFIG_DISPLAY_NAMES["B"],
            "purpose": (
                "Measure whether Graphify assistance improves Kernector's "
                "existing RAG capabilities."
            ),
            "technologies": [
                "Kernector RAG pipeline",
                "Graphify / AST-assisted consumer matching",
            ],
            "how_it_works": (
                "Kernector remains the primary analysis path. Graphify supplies "
                "additional code and dependency signals to assist retrieval."
            ),
            "difference_from_baseline": (
                "Adds Graphify-assisted retrieval on top of baseline RAG."
            ),
            "capabilities_evaluated": [
                "Same planning-time impact questions as the baseline",
                "Graphify-assisted consumer and code-impact matching",
            ],
        },
        {
            "id": "C",
            "display_name": CONFIG_DISPLAY_NAMES["C"],
            "purpose": (
                "Measure whether Graphify-primary retrieval can replace RAG "
                "without losing cross-source impact coverage."
            ),
            "technologies": [
                "Graphify-first consumer matching",
                "Kernector evaluation harness only; RAG is not the primary retriever",
            ],
            "how_it_works": (
                "Graphify is the primary retrieval path for consumer matching. "
                "The baseline RAG pipeline is not the main retriever."
            ),
            "difference_from_baseline": (
                "Replaces baseline RAG retrieval with Graphify-primary matching."
            ),
            "capabilities_evaluated": [
                "Consumer matching",
                "Code and dependency impact retrieval",
            ],
        },
        {
            "id": "D",
            "display_name": CONFIG_DISPLAY_NAMES["D"],
            "purpose": (
                "Measure whether standalone oasdiff API change detection is "
                "sufficient for planning-time analysis."
            ),
            "technologies": [
                "oasdiff OpenAPI contract differencing",
                "Kernector contract-change adapter",
            ],
            "how_it_works": (
                "oasdiff compares API contract revisions and reports breaking or "
                "compatible changes. Kernector AI retrieval is not used."
            ),
            "difference_from_baseline": (
                "Replaces RAG with contract-diff detection only."
            ),
            "capabilities_evaluated": [
                "API field-level breaking-change detection",
                "Contract-diff baseline; broader impact may be unsupported",
            ],
        },
        {
            "id": "E",
            "display_name": CONFIG_DISPLAY_NAMES["E"],
            "purpose": (
                "Measure whether combining oasdiff, AI, and cross-source evidence "
                "improves planning-time impact analysis."
            ),
            "technologies": [
                "oasdiff contract deltas",
                "Kernector AI analysis",
                "Cross-source project evidence",
            ],
            "how_it_works": (
                "Contract changes from oasdiff are combined with AI reasoning "
                "over requirements, code, tests, and documentation."
            ),
            "difference_from_baseline": (
                "Adds API contract-change detection and explicit cross-source "
                "evidence to the baseline RAG path."
            ),
            "capabilities_evaluated": [
                "Contract detection",
                "Downstream impact across project sources",
                "Cross-source evidence coverage",
            ],
        },
        {
            "id": "H1",
            "display_name": CONFIG_DISPLAY_NAMES["H1"],
            "purpose": (
                "Measure whether adding oasdiff to Graphify-assisted RAG "
                "improves planning-time impact analysis."
            ),
            "technologies": [
                "Kernector RAG pipeline",
                "Graphify CLI code and dependency retrieval",
                "oasdiff OpenAPI contract differencing",
            ],
            "how_it_works": (
                "Graphify-assisted RAG runs after persisted oasdiff contract "
                "evidence is attached. This variant stays evaluation-only."
            ),
            "difference_from_baseline": (
                "Adds Graphify retrieval and oasdiff contract evidence to RAG."
            ),
            "capabilities_evaluated": [
                "API change detection",
                "Code and dependency impact",
                "Cross-source requirement and test impact",
            ],
        },
        {
            "id": "H2",
            "display_name": CONFIG_DISPLAY_NAMES["H2"],
            "purpose": (
                "Measure whether oasdiff plus Graphify-primary retrieval can "
                "cover impact analysis without baseline RAG as the primary "
                "retriever."
            ),
            "technologies": [
                "Graphify CLI code and dependency retrieval",
                "oasdiff OpenAPI contract differencing",
                "Shared downstream impact reasoning",
            ],
            "how_it_works": (
                "Graphify-primary retrieval runs after persisted oasdiff "
                "contract evidence is attached. Empty Graphify hits fail closed."
            ),
            "difference_from_baseline": (
                "Replaces baseline RAG retrieval with Graphify-primary matching "
                "and adds oasdiff contract evidence."
            ),
            "capabilities_evaluated": [
                "API change detection",
                "Graphify-primary code impact",
                "Missing cross-source evidence",
            ],
        },
        {
            "id": "F",
            "display_name": CONFIG_DISPLAY_NAMES["F"],
            "purpose": (
                "Compare Kernector configurations with external competitor "
                "products using documented evidence and, when authorized, "
                "hands-on evaluation."
            ),
            "technologies": competitor_products,
            "how_it_works": (
                "Capability matrices are revalidated from public documentation. "
                "Hands-on runs require authorized access; otherwise results stay "
                "INCONCLUSIVE. Documented claims are not measured scores."
            ),
            "difference_from_baseline": (
                "These are external products, not Kernector pipelines."
            ),
            "capabilities_evaluated": [
                "Shared competitor capability heatmap",
                "Planning-time impact where the product category applies",
                "Documented versus measured evidence separation",
            ],
        },
        {
            "id": "G",
            "display_name": CONFIG_DISPLAY_NAMES["G"],
            "purpose": (
                "Measure an external toolchain that does not use Kernector "
                "retrieval, indexing, reasoning, orchestration, or analysis."
            ),
            "technologies": [
                "Graphify",
                "Claude Code",
                "Jira MCP (Model Context Protocol)",
            ],
            "how_it_works": (
                "Graphify, Claude Code, and Jira MCP operate as an external "
                "stack. Kernector is not used."
            ),
            "difference_from_baseline": (
                "No Kernector pipeline. This is an external alternative to the "
                "baseline RAG path."
            ),
            "capabilities_evaluated": [
                "Same planning-time impact questions as the baseline",
                "Native toolchain capabilities, documented when used",
            ],
        },
        {
            "id": "G+oasdiff",
            "display_name": CONFIG_DISPLAY_NAMES["G+oasdiff"],
            "purpose": (
                "Measure the external toolchain plus local oasdiff API change "
                "detection."
            ),
            "technologies": [
                "Graphify",
                "Claude Code",
                "Jira MCP (Model Context Protocol)",
                "oasdiff OpenAPI contract differencing",
            ],
            "how_it_works": (
                "Same external toolchain as Configuration G, with local oasdiff "
                "added for API contract diffs. Kernector is not used."
            ),
            "difference_from_baseline": (
                "External toolchain plus contract-diff detection, still without "
                "Kernector."
            ),
            "capabilities_evaluated": [
                "External toolchain planning-time impact",
                "API change detection via oasdiff",
            ],
        },
    ]


def _glossary() -> list[dict[str, str]]:
    """Return glossary entries for readers unfamiliar with the protocol.

    Returns:
        list[dict[str, str]]: Term and definition pairs.
    """
    return [
        {
            "term": "RAG",
            "definition": (
                "Retrieval-Augmented Generation. The model answers using "
                "retrieved project evidence rather than model memory alone."
            ),
        },
        {
            "term": "Graphify",
            "definition": (
                "Code and dependency graph tooling used to assist or replace "
                "retrieval during impact analysis."
            ),
        },
        {
            "term": "oasdiff",
            "definition": (
                "An OpenAPI specification differencing tool that reports API "
                "contract changes between two revisions."
            ),
        },
        {
            "term": "MCP",
            "definition": (
                "Model Context Protocol. A standard way for AI tools to access "
                "systems such as Jira."
            ),
        },
        {
            "term": "API",
            "definition": (
                "Application Programming Interface. In this benchmark, usually "
                "HTTP/OpenAPI contracts."
            ),
        },
        {
            "term": "AI",
            "definition": "Artificial intelligence, here meaning model-based analysis.",
        },
        {
            "term": "Precision",
            "definition": "Share of reported impacts that are correct.",
        },
        {
            "term": "Recall",
            "definition": "Share of actual impacts that were found.",
        },
        {
            "term": "F1",
            "definition": (
                "F1 score: the harmonic mean of Precision and Recall. This is "
                "a metric, not a competitor product."
            ),
        },
        {
            "term": "CI95",
            "definition": "95% confidence interval around a measured score.",
        },
        {
            "term": "N/A",
            "definition": "Measurement not available. Never treated as zero.",
        },
        {
            "term": "INCONCLUSIVE",
            "definition": "Evidence is insufficient for an acceptance decision.",
        },
        {
            "term": "GT",
            "definition": "Ground truth: the frozen expected impact set.",
        },
    ]


def _exploratory_run(runs: dict[str, dict[str, dict[str, Any]]], config: str) -> dict[str, Any]:
    """Return one exploratory run payload or an empty mapping."""
    return dict(runs.get("exploratory", {}).get(config) or {})


def _impact_total(payload: dict[str, Any]) -> Any:
    """Return exploratory impact totals from overlay summary or cases."""
    summary = payload.get("summary") or {}
    if "total_impacts" in summary:
        return summary.get("total_impacts")
    cases = payload.get("cases") or []
    if cases and all(isinstance(case, dict) and "impact_count" in case for case in cases):
        return sum(int(case.get("impact_count") or 0) for case in cases)
    return payload.get("total_impacts")


def _na(value: Any) -> str:
    """Render a missing measurement as N/A.

    Args:
        value (Any): Measurement or ``None``.

    Returns:
        str: Display string.
    """
    return "N/A" if value is None else str(value)


def _graphify_incremental_value(runs: dict[str, dict[str, dict[str, Any]]]) -> str:
    """Summarize Graphify incremental value from exploratory B/C artifacts."""
    c_payload = _exploratory_run(runs, "C")
    b_payload = _exploratory_run(runs, "B")
    a_payload = _exploratory_run(runs, "A")
    if b_payload.get("mean_graphify_hits") is not None or c_payload.get(
        "mean_graphify_hits"
    ) is not None:
        prefix = (
            "Last-measured t137u Graphify incremental value. t143u did not rerun "
            "LLM configurations. "
            if _t143u_summary()
            else ""
        )
        return (
            prefix
            + f"{CONFIG_DISPLAY_NAMES['A']} exploratory impacts="
            f"{_impact_total(a_payload)} claim_citations="
            f"{a_payload.get('claim_citation_valid')}/"
            f"{a_payload.get('claim_citation_total')}. "
            f"{CONFIG_DISPLAY_NAMES['B']} exploratory impacts="
            f"{_impact_total(b_payload)} claim_citations="
            f"{b_payload.get('claim_citation_valid')}/"
            f"{b_payload.get('claim_citation_total')} "
            f"mean_graphify_hits={b_payload.get('mean_graphify_hits')} "
            f"query_truncated_cases={b_payload.get('query_truncated_cases')} "
            f"sample_size={b_payload.get('sample_size')}. "
            f"{CONFIG_DISPLAY_NAMES['C']} exploratory impacts="
            f"{_impact_total(c_payload)} claim_citations="
            f"{c_payload.get('claim_citation_valid')}/"
            f"{c_payload.get('claim_citation_total')} "
            f"mean_graphify_hits={c_payload.get('mean_graphify_hits')} "
            f"rag_fallback_used_cases={c_payload.get('rag_fallback_used_cases')} "
            f"graphify_only_retrieval_cases="
            f"{c_payload.get('graphify_only_retrieval_cases')} "
            f"no_assemble_rag_cases={c_payload.get('no_assemble_rag_cases')} "
            f"residual_rag_cases={c_payload.get('residual_rag_cases')} "
            f"sample_size={c_payload.get('sample_size')}. "
            "Config C isolation probe reports rag_fallback_used_cases="
            f"{c_payload.get('rag_fallback_used_cases')} and residual_rag_cases="
            f"{c_payload.get('residual_rag_cases')} on the current "
            "exploratory rerun (Graphify-only evidence path). Larger mean hit "
            "counts are retrieval volume, not an improvement. This is not acceptance "
            "Precision/Recall/F1. Production Graphify adapter remains #731."
        )
    if c_payload.get("measured") is True or b_payload.get("measured") is True:
        return (
            f"{CONFIG_DISPLAY_NAMES['A']} exploratory relationship-neighbor "
            f"coverage mean={a_payload.get('mean_relationship_neighbor_coverage')} "
            f"on cases_with_neighbors={a_payload.get('cases_with_neighbors')}. "
            f"{CONFIG_DISPLAY_NAMES['C']} exploratory coverage "
            f"mean={c_payload.get('mean_relationship_neighbor_coverage')} "
            f"sample_size={c_payload.get('sample_size')}. "
            f"{CONFIG_DISPLAY_NAMES['B']} evaluation-side fusion coverage "
            f"mean={b_payload.get('mean_fusion_relationship_neighbor_coverage')} "
            f"improved_vs_a_cases={b_payload.get('fusion_improved_vs_a_cases')}. "
            "This is not acceptance Precision/Recall/F1. Product fusion remains "
            "unimplemented; production Graphify adapter remains #731."
        )
    return (
        "Graphify incremental value is not quantified (null / INCONCLUSIVE). "
        f"{CONFIG_DISPLAY_NAMES['B']} and {CONFIG_DISPLAY_NAMES['C']} acceptance "
        "paths were not scored. Production Graphify adapter remains #731."
    )


def _oasdiff_incremental_value(runs: dict[str, dict[str, dict[str, Any]]]) -> str:
    """Summarize oasdiff incremental value from exploratory D/E artifacts."""
    payload = _exploratory_run(runs, "D")
    e_payload = _exploratory_run(runs, "E")
    if payload.get("measured") is True:
        findings = payload.get("finding_count")
        label = payload.get("label") or payload.get("status")
        e_note = "Runtime hybrid Config E has not produced a measured overlay."
        if e_payload.get("measured") is True:
            e_note = (
                f"{CONFIG_DISPLAY_NAMES['E']} runtime hybrid measured="
                f"{e_payload.get('measured')} label={e_payload.get('label')} "
                f"sample_size={e_payload.get('sample_size')} "
                f"successful_cases={e_payload.get('successful_cases')}."
            )
        cli = _rca_json("oasdiff_cli_standalone.json")
        ingest = _rca_json("oasdiff_standalone_public.json")
        return (
            f"{CONFIG_DISPLAY_NAMES['D']} exploratory run measured "
            f"finding_count={findings} label={label}. Dataset same-contract "
            "OpenAPI revision pairs remain required for corpus scoring. "
            f"Standalone CLI oasdiff on public pairs successful_pairs="
            f"{_na(cli.get('successful_pairs'))}/{_na(cli.get('pair_count'))} "
            f"precision={_na(cli.get('precision'))} recall={_na(cli.get('recall'))} "
            f"missed_contract_changes={_na(cli.get('missed_contract_changes'))} "
            f"incorrect_classifications={_na(cli.get('incorrect_classifications'))}. "
            f"Product ingest successful_pairs="
            f"{_na((ingest.get('pair_count') or 0) - (ingest.get('failed_pairs') or 0))}/"
            f"{_na(ingest.get('pair_count'))}. "
            f"{e_note} Acceptance scores stay null."
        )
    return (
        "oasdiff incremental value is not quantified (null / INCONCLUSIVE). "
        f"{CONFIG_DISPLAY_NAMES['D']} and {CONFIG_DISPLAY_NAMES['E']} harness "
        "paths are wired; measured oasdiff runs have not produced acceptance scores."
    )


def _case_lines(score: dict[str, Any], *, limit: int | None = None) -> list[str]:
    """Return compact actual-versus-expected lines for applicable cases."""
    lines: list[str] = []
    for case in score.get("cases") or []:
        if case.get("status") != "APPLICABLE":
            continue
        hits = ", ".join(case.get("retrieved_expected_hits") or []) or "none"
        missing = ", ".join(case.get("missing_from_retrieval") or []) or "none"
        lines.append(
            f"{case.get('case_id')}: expected_hits=[{hits}] missing=[{missing}] "
            f"hooks_retrieved={case.get('shopnova_hooks_retrieved', case.get('hooks_retrieved'))}"
        )
        if limit is not None and len(lines) >= limit:
            break
    return lines


def _integration_before_after_line() -> str:
    """Compare post-fix overlays with the current exploratory B/C overlays."""
    before_b = _load_history_overlay("postfix_rerun/B.json")
    before_c = _load_history_overlay("postfix_rerun/C.json")
    after_runs = _load_run_artifacts()
    after_b = _exploratory_run(after_runs, "B")
    after_c = _exploratory_run(after_runs, "C")
    return (
        "Config B before impacts="
        f"{_na(_impact_total(before_b))} citations="
        f"{_na(before_b.get('claim_citation_valid'))}/"
        f"{_na(before_b.get('claim_citation_total'))} mean_graphify_hits="
        f"{_na(before_b.get('mean_graphify_hits'))} query_truncated_cases="
        f"{_na(before_b.get('query_truncated_cases'))}; after impacts="
        f"{_na(_impact_total(after_b))} citations="
        f"{_na(after_b.get('claim_citation_valid'))}/"
        f"{_na(after_b.get('claim_citation_total'))} mean_graphify_hits="
        f"{_na(after_b.get('mean_graphify_hits'))} query_truncated_cases="
        f"{_na(after_b.get('query_truncated_cases'))}. "
        "Config C before impacts="
        f"{_na(_impact_total(before_c))} citations="
        f"{_na(before_c.get('claim_citation_valid'))}/"
        f"{_na(before_c.get('claim_citation_total'))} mean_graphify_hits="
        f"{_na(before_c.get('mean_graphify_hits'))} rag_fallback_used_cases="
        f"{_na(before_c.get('rag_fallback_used_cases'))}; after impacts="
        f"{_na(_impact_total(after_c))} citations="
        f"{_na(after_c.get('claim_citation_valid'))}/"
        f"{_na(after_c.get('claim_citation_total'))} mean_graphify_hits="
        f"{_na(after_c.get('mean_graphify_hits'))} rag_fallback_used_cases="
        f"{_na(after_c.get('rag_fallback_used_cases'))} "
        f"graphify_only_retrieval_cases="
        f"{_na(after_c.get('graphify_only_retrieval_cases'))} "
        f"no_assemble_rag_cases={_na(after_c.get('no_assemble_rag_cases'))} "
        f"residual_rag_cases={_na(after_c.get('residual_rag_cases'))}."
    )


T76U_EXPERIMENT_TITLES: tuple[tuple[str, str], ...] = (
    ("GV1", "Official Graphify native query and traversal"),
    ("GV2", "Official Graphify native AI-agent/GraphRAG workflow"),
    ("GV3", "Current Kernector Graphify integration"),
    ("GV4", "Graphify with entity-aware query construction"),
    ("GV5", "Graphify with targeted traversal and evidence ranking"),
    ("GV6", "Graphify with supported semantic or framework-aware extraction"),
    ("GV7", "Kernector RAG + corrected Graphify integration"),
    ("GV8", "Existing Kernector RAG baseline"),
    ("GV9", "Deterministic dependency extraction baseline"),
)


def _t76u_summary() -> dict[str, Any]:
    """Load the persisted t76u investigation summary.

    Returns:
        dict[str, Any]: Summary payload, or an empty dict when missing.
    """
    return _rca_json("t76u_summary.json")


def _t76u_compact_misses(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Return remaining-miss case identifiers without unused nested fields.

    Args:
        row (dict[str, Any]): One Graphify experiment metric block.

    Returns:
        list[dict[str, Any]]: Compact remaining-miss records.
    """
    compact: list[dict[str, Any]] = []
    for item in row.get("remaining_misses") or []:
        if not isinstance(item, dict):
            continue
        compact.append(
            {
                "case_id": item.get("case_id"),
                "missing": list(item.get("missing") or []),
            }
        )
    return compact


def _t76u_experiment_rows() -> list[dict[str, Any]]:
    """Map persisted t76u Graphify experiments onto dashboard experiment cards.

    Returns:
        list[dict[str, Any]]: GV1–GV9 experiment rows. Missing metrics stay None.
    """
    summary = _t76u_summary()
    metrics = summary.get("metrics") or {}
    resources = summary.get("resources") or {}
    rows: list[dict[str, Any]] = []
    for ident, title in T76U_EXPERIMENT_TITLES:
        block = metrics.get(ident) or {}
        resource = resources.get(ident) or {}
        retrieval = block.get("held_out_retrieval") or {}
        selected = block.get("held_out_selected") or {}
        shopnova = block.get("held_out_shopnova_only_retrieval") or {}
        status = block.get("status") or (
            "BLOCKED" if ident in {"GV7", "GV8"} and not retrieval else "diagnostic"
        )
        current_llm = _rca_json("t137u_llm_scores.json") or _rca_json(
            "t103u_llm_scores.json"
        )
        current_block = (current_llm.get(ident) or {}) if ident in {"GV7", "GV8"} else {}
        if str(current_block.get("status") or "") == "MEASURED":
            retrieval = current_block.get("held_out_retrieval") or retrieval
            status = "MEASURED"
        rows.append(
            {
                "id": ident,
                "title": title,
                "dataset": "graphify_dependency",
                "precision": retrieval.get("precision"),
                "recall": retrieval.get("recall"),
                "f1": retrieval.get("f1"),
                "selected_f1": selected.get("f1"),
                "false_positive": retrieval.get("false_positive"),
                "false_negative": retrieval.get("false_negative"),
                "mean_elapsed_ms": retrieval.get("mean_elapsed_ms"),
                "mean_hit_count": retrieval.get("mean_hit_count"),
                "shopnova_only_f1": shopnova.get("f1"),
                "cross_repository_recall": block.get("cross_repository_recall"),
                "direct_recall": block.get("direct_recall"),
                "cpu_seconds": resource.get("cpu_seconds"),
                "max_rss_mb": resource.get("max_rss_mb"),
                "wall_ms": resource.get("wall_ms"),
                "indexing_elapsed_ms": resource.get("indexing_elapsed_ms"),
                "indexed_file_count": resource.get("indexed_file_count"),
                "token_consumption": resource.get("token_consumption"),
                "status": status,
                "blocked_reason": block.get("reason"),
                "remaining_miss_count": (
                    None
                    if block.get("remaining_misses") is None
                    else len(_t76u_compact_misses(block))
                ),
                "acceptance_grade": False,
                "diagnostic": True,
            }
        )
    return rows


def _t76u_capability_table() -> dict[str, Any]:
    """Return the official-versus-Kernector Graphify capability comparison.

    Returns:
        dict[str, Any]: Public capability comparison artifact.
    """
    return _rca_json("t76u_capability_comparison.json")


def _t76u_native_investigation() -> dict[str, Any]:
    """Return compact t76u findings for the Graphify dashboard tab.

    Returns:
        dict[str, Any]: Investigation payload with confirmed and unconfirmed causes.
    """
    summary = _t76u_summary()
    if not summary:
        return {}
    metrics = summary.get("metrics") or {}
    remaining = {
        ident: _t76u_compact_misses(metrics.get(ident) or {})
        for ident, _title in T76U_EXPERIMENT_TITLES
        if (metrics.get(ident) or {}).get("remaining_misses")
    }
    return {
        "acceptance_status": summary.get("acceptance_status"),
        "graphify_decision": summary.get("graphify_decision"),
        "investigation_completed": summary.get("investigation_completed"),
        "architecture_decision_provisional_until_investigation": summary.get(
            "architecture_decision_provisional_until_investigation"
        ),
        "using_graphify_correctly": summary.get("using_graphify_correctly"),
        "using_graphify_correctly_note": summary.get("using_graphify_correctly_note"),
        "native_outperforms_kernector": summary.get("native_outperforms_kernector"),
        "entity_aware_outperforms_kernector": summary.get(
            "entity_aware_outperforms_kernector"
        ),
        "targeted_outperforms_kernector": summary.get("targeted_outperforms_kernector"),
        "deterministic_outperforms_kernector_graphify": summary.get(
            "deterministic_outperforms_kernector_graphify"
        ),
        "gv6_full_scope_f1_higher_than_gv3": summary.get(
            "gv6_full_scope_f1_higher_than_gv3"
        ),
        "gv6_shopnova_only_outperforms_gv3": summary.get(
            "gv6_shopnova_only_outperforms_gv3"
        ),
        "incremental_value_over_rag": summary.get("incremental_value_over_rag"),
        "improves_code_dependency_without_harming_cross_source": summary.get(
            "improves_code_dependency_without_harming_cross_source"
        ),
        "can_replace_rag": summary.get("can_replace_rag"),
        "can_replace_retrieval_components": summary.get(
            "can_replace_retrieval_components"
        ),
        "complexity_justified": summary.get("complexity_justified"),
        "citation_validation_weakened": summary.get("citation_validation_weakened"),
        "production_graphify_implemented": summary.get("production_graphify_implemented"),
        "construction_coverage": summary.get("construction_coverage"),
        "held_out_retrieval_f1": summary.get("held_out_retrieval_f1"),
        "confirmed_failures": summary.get("confirmed_failures"),
        "unconfirmed_hypotheses": summary.get("unconfirmed_hypotheses"),
        "evaluation_side_fixes": summary.get("evaluation_side_fixes"),
        "llm_rerun": summary.get("llm_rerun"),
        "statistical_support": summary.get("statistical_support"),
        "implementation_proposal": _rca_json("t76u_implementation_proposal.json"),
        "remaining_misses": remaining,
        "level_3_downstream_impact": (
            "MEASURED_DIAGNOSTIC" if _t103u_summary() else "BLOCKED"
        ),
        "note": summary.get("note"),
    }


def _t76u_rca_appendix() -> str:
    """Summarize t76u native-workflow findings for Graphify RCA text.

    Returns:
        str: RCA appendix, or an empty string when t76u artifacts are missing.
    """
    summary = _t76u_summary()
    if not summary:
        return ""
    capability = _t76u_capability_table()
    coverage = summary.get("construction_coverage") or {}
    f1 = summary.get("held_out_retrieval_f1") or {}
    lines = [
        "",
        "t76u Graphify native workflow and integration validation:",
        f"Installed {capability.get('installed_version') or 'N/A'}; "
        f"PyPI latest {capability.get('pypi_latest') or 'N/A'}.",
        f"Using Graphify correctly: {summary.get('using_graphify_correctly')}. "
        f"{summary.get('using_graphify_correctly_note') or ''}".strip(),
        "Native GV1 held-out retrieval F1="
        f"{_na(f1.get('GV1'))}; native GV2 F1={_na(f1.get('GV2'))}; "
        f"current Kernector GV3 F1={_na(f1.get('GV3'))}.",
        f"Entity-aware GV4 F1={_na(f1.get('GV4'))}; targeted GV5 F1={_na(f1.get('GV5'))}; "
        f"code-only GV6 F1={_na(f1.get('GV6'))}; deterministic GV9 F1={_na(f1.get('GV9'))}.",
        (
            "GV7 and GV8 are MEASURED on frozen DeepSeek via OpenRouter. "
            "Native workflow did not outperform current Kernector integration "
            "on this held-out set."
            if _t103u_summary()
            else (
                "GV7 and GV8 remain BLOCKED. Native workflow did not outperform "
                "current Kernector integration on this held-out set."
            )
        ),
        f"Required-edge coverage {coverage.get('required_edge_present')}/"
        f"{coverage.get('required_edge_total')}="
        f"{_na(coverage.get('required_edge_coverage'))}. "
        f"Reported relationship coverage including node-only scenarios="
        f"{_na(coverage.get('reported_relationship_coverage'))}.",
        "GV6 full-scope F1 is a ShopNova code-only scope artifact and is not a "
        "RAG-replacement win.",
        "Confirmed classes: "
        + ", ".join(
            str(item.get("class"))
            for item in (summary.get("confirmed_failures") or [])
            if item.get("class")
        )
        + ".",
        "Unconfirmed: QUERY_CONSTRUCTION_DEFECT is not the cause of poor GV3 "
        "scores. INCORRECT_NATIVE_USAGE is a usage difference and is not the "
        "cause of poor GV3 F1.",
        "Evaluation-side fixes: "
        + " ".join(str(item) for item in (summary.get("evaluation_side_fixes") or [])),
        "Citation validation was not weakened. Production Graphify remains #731.",
        f"t76u Graphify decision: {summary.get('graphify_decision')}. "
        f"Acceptance remains {summary.get('acceptance_status')}.",
        str(summary.get("statistical_support") or ""),
    ]
    appendix = "\n".join(line for line in lines if line)
    if _t143u_summary():
        t143u = _t143u_summary() or {}
        scores = t143u.get("graphify_held_out_scores") or {}
        native = scores.get("native_graphify") or {}
        g5 = scores.get("integrated_g5") or {}
        g7 = scores.get("improved_g7") or {}
        g8 = scores.get("enriched_g8") or {}
        lexical = scores.get("native_kernector_lexical") or {}
        current = (
            "t143u current Graphify diagnostics. "
            f"Native Graphify held-out file-retrieval F1={_na(native.get('f1'))}. "
            f"Integrated G5 F1={_na(g5.get('f1'))}. "
            f"Improved G7 F1={_na(g7.get('f1'))}. "
            f"Framework-enriched G8 F1={_na(g8.get('f1'))}. "
            f"Native Kernector lexical F1={_na(lexical.get('f1'))}. "
            f"Framework relationship coverage="
            f"{_na(t143u.get('framework_relationship_coverage'))}. "
            f"Config C total impacts={_na(t143u.get('config_c_total_impacts'))}. "
            "Graphify file-retrieval F1 is not Change Impact F1. "
            "Acceptance P/R/F1 stay null until eligible frozen ground truth exists."
        )
        return (
            current
            + "\nHistorical t76u Graphify RCA follows. "
            + appendix
            + "\nHistorical t81u, t103u, and t137u Graphify diagnostics are "
            "recorded only on the History tab."
        )
    t81u = _t81u_rca_appendix()
    if t81u:
        appendix = appendix + "\n" + t81u
    t103u = _t103u_rca_appendix()
    if t103u:
        appendix = appendix + "\n" + t103u
    t137u = _t137u_rca_appendix()
    if t137u:
        appendix = appendix + "\n" + t137u
    return appendix


def _t103u_rca_appendix() -> str:
    """Summarize t103u DeepSeek reruns for RCA text.

    Returns:
        str: RCA appendix, or an empty string when t103u artifacts are missing.
    """
    summary = _t103u_summary()
    if not summary:
        return ""
    comparison = summary.get("comparison") or {}
    return "\n".join(
        [
            "",
            "t103u DeepSeek OpenRouter rerun:",
            f"Frozen chat model {summary.get('chat_model')}; embeddings "
            f"{summary.get('embedding_model')} unchanged.",
            "Historical GPT-5-mini Config A/B/C/E/H1/H2 results remain archived.",
            f"GV7 status={summary.get('gv7_status')}; "
            f"GV8 status={summary.get('gv8_status')}.",
            f"Config A exploratory impacts="
            f"{_na(comparison.get('config_a_total_impacts'))}; "
            f"held-out retrieval F1="
            f"{_na(comparison.get('config_a_held_out_retrieval_f1'))} because "
            "Normal RAG unique files are catalog identifiers, not code paths.",
            f"Config B exploratory impacts="
            f"{_na(comparison.get('config_b_total_impacts'))}; "
            f"held-out retrieval F1="
            f"{_na(comparison.get('config_b_held_out_retrieval_f1'))}.",
            f"Config C exploratory impacts="
            f"{_na(comparison.get('config_c_total_impacts'))}; "
            f"silent RAG fallback="
            f"{_na(comparison.get('config_c_silent_rag_fallback'))}.",
            f"Native Graphify DeepSeek-via-OpenRouter="
            f"{summary.get('gv2_deepseek_openrouter')}. "
            "GV1 LLM-free baseline is unchanged.",
            "Retrieval quality is reported separately from impact prediction. "
            "Acceptance P/R/F1 stay null.",
            f"t103u Graphify decision: {summary.get('graphify_decision')}. "
            f"oasdiff decision: {summary.get('oasdiff_decision')}. "
            f"GraphRAG approach: {summary.get('graphrag_approach')}. "
            f"Acceptance remains {summary.get('acceptance_status')}.",
            str(summary.get("recommendation_note") or ""),
        ]
    )


def _t81u_rca_appendix() -> str:
    """Summarize t81u remaining Graphify validation for RCA text.

    Returns:
        str: RCA appendix, or an empty string when t81u artifacts are missing.
    """
    summary = _t81u_summary()
    if not summary:
        return ""
    construction = _rca_json("t81u_construction_validation.json")
    return "\n".join(
        [
            "",
            "t81u remaining Graphify validation:",
            "Semantic extraction is supported for documents, papers, and images. "
            "Code graphs remain tree-sitter AST.",
            f"AST required-edge coverage={_na(summary.get('ast_required_edge_coverage'))}; "
            f"semantic required-edge coverage="
            f"{_na(summary.get('semantic_required_edge_coverage'))}; "
            f"previous baseline="
            f"{_na(summary.get('previous_required_edge_coverage'))}.",
            "Semantic recovered required edges: "
            + (
                ", ".join(summary.get("semantic_recovered_required_edges") or [])
                or "none"
            )
            + ".",
            "Still missing required edges: "
            + ", ".join(summary.get("still_missing_required_edges") or [])
            + ".",
            "GV2 was not the complete documented native agent workflow. "
            f"Documented native-agent held-out F1="
            f"{_na(summary.get('documented_native_agent_held_out_f1'))}; "
            f"relationship F1="
            f"{_na(summary.get('documented_native_agent_relationship_f1'))}.",
            (
                (
                    "Historical t81u GV7/GV8 status was "
                    f"{_na(summary.get('gv7_status'))}/"
                    f"{_na(summary.get('gv8_status'))} during GPT-5-mini TOS rejection. "
                    "Current t103u GV7/GV8 are MEASURED on frozen DeepSeek via OpenRouter."
                )
                if _t103u_summary()
                else (
                    f"GV7 status={_na(summary.get('gv7_status'))}; "
                    f"GV8 status={_na(summary.get('gv8_status'))}. "
                    "OpenRouter chat for frozen openai/gpt-5-mini is blocked when the "
                    "authenticated request returns HTTP 403 Terms of Service. "
                    "Embeddings remain available."
                )
            ),
            "Evaluation-only code_dependency mapping does not change production "
            "citation validation or ALLOWED_IMPACT_KINDS. "
            f"Live remapped valid_count="
            f"{_na((summary or {}).get('code_dependency_live_valid_count'))}.",
            f"ERPNext/Frappe semantic extract status="
            f"{_na(summary.get('erpnext_frappe_semantic'))}.",
            f"t81u Graphify decision: {summary.get('graphify_decision')}. "
            f"GraphRAG approach: {summary.get('graphrag_approach')}. "
            f"Acceptance remains {summary.get('acceptance_status')}.",
            str(summary.get("recommendation_note") or ""),
            "ShopNova AST nodes="
            f"{_na((construction.get('shopnova_ast') or {}).get('nodes'))} "
            "semantic nodes="
            f"{_na((construction.get('shopnova_semantic') or {}).get('nodes'))}.",
        ]
    )


def _graphify_rca_text() -> str:
    """Build Graphify root-cause analysis from standalone score artifacts."""
    before = _rca_json("graphify_standalone_before_score.json")
    after = _rca_json("graphify_standalone_after_score.json")
    current = _rca_json("graphify_standalone_current_format_score.json")
    recovered = _rca_json("graphify_standalone_after_recovery_score.json")
    capability = _rca_json("graphify_standalone_capability_score.json")
    inventory = _rca_json("graphify_index_inventory.json")
    before_ret = before.get("retrieval") or {}
    after_ret = after.get("retrieval") or {}
    recovered_p = recovered.get("retrieval_precision")
    recovered_r = recovered.get("retrieval_recall")
    recovered_f1 = recovered.get("retrieval_f1")
    hooks = recovered.get("hooks_retrieved_cases")
    hooks_expected = recovered.get("hooks_expected_cases") or after.get("hooks_expected_cases") or 22
    case_block = "\n".join(_case_lines(recovered or after))
    code = (capability.get("capabilities") or {}).get("code_dependency_detection") or {}
    cross = (capability.get("capabilities") or {}).get("cross_repository_impact") or {}
    shop = (inventory.get("graphs") or {}).get("shopnova") or {}
    freshness = _rca_json("graphify_freshness.json")
    shop_fresh = (freshness.get("graphs") or {}).get("shopnova") or {}
    erp_fresh = (freshness.get("graphs") or {}).get("erpnext") or {}
    frappe_fresh = (freshness.get("graphs") or {}).get("frappe") or {}
    erp = (inventory.get("graphs") or {}).get("erpnext") or {}
    frappe = (inventory.get("graphs") or {}).get("frappe") or {}
    direct = _rca_json("graphify_direct_queries.json")
    direct_lines = []
    for item in direct.get("results") or []:
        hits = ", ".join(item.get("expected_hits") or []) or "none"
        missing = ", ".join(item.get("missing") or []) or "none"
        direct_lines.append(
            f"{item.get('id')}: query={item.get('query')} "
            f"expected_hits=[{hits}] missing=[{missing}] "
            f"affected_empty={item.get('no_affected_nodes')}"
        )
    direct_block = "\n".join(direct_lines) or "N/A"
    remaining = []
    for case in recovered.get("cases") or []:
        missing = case.get("missing_from_retrieval") or []
        if case.get("status") == "APPLICABLE" and missing:
            remaining.append(f"{case.get('case_id')} missing={', '.join(missing)}")
    remaining_block = "\n".join(remaining) or "none"
    return (
        "Architecture decision: IMPROVE.\n"
        "Primary root cause: Graphify AST extraction does not emit ShopNova "
        "doctype_js / doctype_list_js / app_include_js registration edges, so "
        "shopnova/hooks.py is indexed with degree "
        f"{_na(shop.get('app_hooks_degree'))}. Ticket queries never mention "
        "hooks, so retrieval missed the registration module. Larger retrieved hit "
        "counts are pre-selection volume from erpnext and frappe graphs, not "
        "better dependency recovery. Direct Graphify query of sre_list and "
        "reservation_counters retrieves the consumer JS and API function; "
        "affected from sre_list.js returns no nodes.\n"
        "Graphs index the actual ShopNova, ERPNext, and Frappe checkouts used by "
        "the ShopNova scenarios. Standalone Graphify ran without Kernector LLM "
        f"reasoning. ShopNova HEAD={_na(shop.get('git_head'))} "
        f"missing_py_js={_na(shop.get('disk_py_js_missing_from_graph'))} "
        f"hooks_degree={_na(shop.get('app_hooks_degree'))}. "
        f"ERPNext HEAD={_na(erp.get('git_head'))} "
        f"missing_py_js={_na(erp.get('disk_py_js_missing_from_graph'))} "
        f"hooks_degree={_na(erp.get('app_hooks_degree'))}. "
        f"Frappe HEAD={_na(frappe.get('git_head'))} "
        f"missing_py_js={_na(frappe.get('disk_py_js_missing_from_graph'))} "
        f"hooks_degree={_na(frappe.get('app_hooks_degree'))}. "
        "Files newer than graph: shopnova="
        f"{_na(shop_fresh.get('files_newer_than_graph'))} erpnext="
        f"{_na(erp_fresh.get('files_newer_than_graph'))} frappe="
        f"{_na(frappe_fresh.get('files_newer_than_graph'))}.\n"
        f"Before-fix standalone retrieval P={_na(before_ret.get('precision'))} "
        f"R={_na(before_ret.get('recall'))} F1={_na(before_ret.get('f1'))} "
        f"mean_hit_count={_na(before.get('mean_hit_count'))}. "
        f"After query-format fix retrieval P={_na(after_ret.get('precision'))} "
        f"R={_na(after_ret.get('recall'))} F1={_na(after_ret.get('f1'))} "
        f"mean_hit_count={_na(after.get('mean_hit_count'))} "
        f"hooks.py retrieved on 0/{_na(after.get('hooks_expected_cases') or 22)} "
        "expected cases.\n"
        f"Identity-format selection recall={_na((current.get('selection') or {}).get('recall'))} "
        f"mean_selected_count={_na(current.get('mean_selected_count'))}; "
        "do not treat more hits or a longer identity line as an improvement.\n"
        f"After registration recovery: retrieval P={_na(recovered_p)} "
        f"R={_na(recovered_r)} F1={_na(recovered_f1)} "
        f"mean_hit_count={_na(recovered.get('mean_hit_count'))} "
        f"hooks.py retrieved on {_na(hooks)}/{_na(hooks_expected)} expected cases. "
        "Recovery adds hooks.py only when a registered file was already retrieved. "
        "It does not reverse-expand from hooks.py. Remaining expected hook misses "
        "are SHN-508, SHN-1014, and SHN-1042 because the registered JS file was "
        "not retrieved.\n"
        f"Capability code-dependency P={_na(code.get('precision'))} "
        f"R={_na(code.get('recall'))} F1={_na(code.get('f1'))}. "
        f"Cross-repository P={_na(cross.get('precision'))} "
        f"R={_na(cross.get('recall'))} F1={_na(cross.get('f1'))} on "
        "SHN-187/SHN-533/SHN-337. Requirement impact, test impact, cross-source "
        "impact, and standalone evidence grounding are NOT_APPLICABLE.\n"
        "Citation quality dropped because Graphify file IDs fail closed as "
        "work_item / requirement / test targets. ALLOWED_IMPACT_KINDS has no "
        "code_dependency kind. Citation validation was not weakened. Config B "
        "truncation mitigation remains in force.\n"
        "Before-versus-after integration results use the post-fix overlays as "
        "the before snapshot and the current recovered overlays as after.\n"
        f"{_integration_before_after_line()}\n"
        "Post-fix B/C mean hits around 160 and recovered mean hits 161 are "
        "volume, not dependency recovery.\n"
        "Acceptance P/R/F1 stay null: labels are single-author source review, "
        "not dual-reviewed frozen ground truth. Graphify predictions were not "
        "used as labels.\n"
        "Direct Graphify queries without Kernector or LLM:\n"
        f"{direct_block}\n"
        "Remaining applicable misses after registration recovery:\n"
        f"{remaining_block}\n"
        "Actual versus expected dependencies:\n"
        f"{case_block or 'N/A'}\n"
        f"{_graphify_experiment_block()}"
        f"{_t76u_rca_appendix()}"
    )


def _graphify_experiment_block() -> str:
    """Summarize diagnostic Graphify FP experiments without adopting a default."""
    payload = _rca_json("fp_experiments_partial.json")
    depth = _rca_json("affected_depth_defect.json")
    experiments = payload.get("experiments") or {}
    if not experiments:
        return "Graphify FP experiments: N/A — experiment scores are not yet recorded."
    lines = [
        "Diagnostic Graphify FP experiments (unique-file scores). "
        "No production retrieval default has been adopted from this table."
    ]
    for name, row in experiments.items():
        lines.append(
            f"{name}: P={_na(row.get('retrieval_precision'))} "
            f"R={_na(row.get('retrieval_recall'))} "
            f"F1={_na(row.get('retrieval_f1'))} "
            f"FP={_na(row.get('false_positive'))} "
            f"selected_P={_na(row.get('selected_precision'))} "
            f"selected_R={_na(row.get('selected_recall'))} "
            f"mean_hits={_na(row.get('mean_hit_count'))}"
        )
    remaining = ", ".join(payload.get("remaining") or []) or "none"
    lines.append(f"Remaining experiments: {remaining}.")
    if depth.get("defect"):
        lines.append(str(depth.get("in_flight_depth_1") or depth.get("note") or ""))
    return "\n".join(line for line in lines if line)


def _oasdiff_rca_text() -> str:
    """Build oasdiff root-cause analysis from public-pair and ingest artifacts."""
    cli = _rca_json("oasdiff_cli_standalone.json")
    ingest = _rca_json("oasdiff_standalone_public.json")
    normalizer = _rca_json("oasdiff_normalizer_public_specs.json")
    diagnosis = _rca_json("public_openapi_diagnosis.json")
    controlled = _rca_json("real_api_controlled_changes_summary.json")
    t143u_controlled = _rca_json("t143u_oasdiff_controlled_score.json")
    if t143u_controlled:
        controlled = {
            **controlled,
            "executed": t143u_controlled.get("executed"),
            "matched_expected": t143u_controlled.get("evaluation_exact_matches"),
            "production_matched_expected": t143u_controlled.get(
                "production_exact_matches"
            ),
        }
    expected = _optional_json(
        REPO / "data" / "eval" / "benchmarks" / "api_contract" / "v1" / "ground_truth.json"
    )
    expected_by_id = {
        pair.get("pair_id"): pair for pair in (expected.get("pairs") or [])
    }
    lines: list[str] = []
    for pair in cli.get("pairs") or []:
        pair_id = pair.get("pair_id")
        label = expected_by_id.get(pair_id) or {}
        findings = ", ".join(pair.get("change_ids") or []) or "none"
        lines.append(
            f"{pair_id}: expected_breaking={_na(label.get('expected_breaking', pair.get('expected_breaking')))} "
            f"mapped_classification={_na(pair.get('classification'))} "
            f"finding_count={_na(pair.get('finding_count'))} "
            f"detected=[{findings}]"
        )
    pair_block = "\n".join(lines) or "N/A"
    return (
        "Architecture decision: REASSESS.\n"
        "Primary root cause: ShopNova and the private corpus lack same-contract "
        "OpenAPI revision pairs because historical source data is missing. That "
        "gap is not an oasdiff engine defect.\n"
        "Public dataset openapi_public_change_eval/v1 is separate from ShopNova "
        "and the private corpus. Expected breaking labels come from independent "
        "YAML review, not oasdiff predictions.\n"
        f"Standalone CLI oasdiff successful_pairs={_na(cli.get('successful_pairs'))}/"
        f"{_na(cli.get('pair_count'))} exploratory precision={_na(cli.get('precision'))} "
        f"recall={_na(cli.get('recall'))} missed_contract_changes="
        f"{_na(cli.get('missed_contract_changes'))} incorrect_classifications="
        f"{_na(cli.get('incorrect_classifications'))}. CLI execution of 5/5 public "
        "pairs is not accuracy scoring. Valid historical pairs for accuracy are "
        "1/5. Historical F1 is undefined because no valid positive label exists. "
        "Detection can succeed while mapped classification stays non_breaking or "
        "unknown: path/schema removals are engine INFO and map to non_breaking "
        "under ADR 0021; parameter removal mapped unknown. Description-only pair "
        "docs-stripped structures are equal, so zero findings are consistent with "
        "structural identity.\n"
        f"Product ingest successful_pairs="
        f"{_na((ingest.get('pair_count') or 0) - (ingest.get('failed_pairs') or 0))}/"
        f"{_na(ingest.get('pair_count'))} failed_pairs={_na(ingest.get('failed_pairs'))}. "
        f"Product normalizer successful={_na(normalizer.get('successful'))} "
        f"failed={_na(normalizer.get('failed'))} of 9 public specs. "
        "OpenAPI 3.1 specs fail invalid_spec on tracing default None; OpenAPI 3.0 "
        "a27cad2f and d9c3021a fail invalid_spec because default 'inf' is not an "
        "integer. ADR 0021 requires fail-closed validation before compare. The "
        "normalizer was not weakened.\n"
        f"Independent diagnosis: product_ok="
        f"{_na(9 - int(diagnosis.get('failed_product_normalizations') or 0))} of 9; "
        f"independently invalid="
        f"{_na(diagnosis.get('failed_product_normalizations'))}; "
        f"Kernector defect candidates="
        f"{_na(len(diagnosis.get('kernector_defect_candidates') or []))}; "
        f"product ingest successful_pairs="
        f"{_na(((diagnosis.get('product_pairs') or {}).get('pair_count') or 0) - sum(1 for pair in ((diagnosis.get('product_pairs') or {}).get('pairs') or []) if not pair.get('ingest_ok')))}/"
        f"{_na((diagnosis.get('product_pairs') or {}).get('pair_count'))}. "
        f"{diagnosis.get('note') or ''}\n"
        f"REAL_API_CONTROLLED_CHANGES: scenario_count="
        f"{_na(controlled.get('scenario_count'))} executed="
        f"{_na(controlled.get('executed'))} evaluation-side exact="
        f"{_na(controlled.get('matched_expected'))} production ADR 0021 exact="
        f"{_na(controlled.get('production_matched_expected', controlled.get('matched_expected')))} "
        f"not_applicable="
        f"{_na(controlled.get('not_applicable'))} blocked="
        f"{_na(controlled.get('blocked'))}. Downstream impact="
        f"{_na(controlled.get('downstream_impact'))} "
        f"({controlled.get('downstream_reason') or 'reason not recorded'}). "
        "Controlled changes are not genuine historical API changes.\n"
        "ShopNova and private corpus D/E/H1/H2 contract scoring is NOT_APPLICABLE. "
        "Runtime pets fixtures stay labeled runtime_not_dataset.\n"
        f"{_hybrid_shared_capability_text()}\n"
        "oasdiff detects contract diffs that RAG cannot see when a valid revision "
        "pair exists. Kernector RAG can identify downstream Jira/test impacts that "
        "oasdiff alone cannot. Combining Graphify and oasdiff is not justified for "
        "production until public ingest and classification mapping are resolved "
        "and frozen dual-reviewed ground truth exists.\n"
        "Actual versus expected API changes:\n"
        f"{pair_block}"
    )


def _hybrid_shared_capability_text() -> str:
    """Return recovered hybrid shared-capability answers from RCA artifacts."""
    hybrid = _rca_json("hybrid_shared_capabilities.json")
    answers = hybrid.get("answers") or {}
    e = (hybrid.get("configs") or {}).get("E") or {}
    h1 = (hybrid.get("configs") or {}).get("H1") or {}
    h2 = (hybrid.get("configs") or {}).get("H2") or {}
    return (
        "Historical 2-case hybrid runtime probes SHN-1030 and SHN-187. "
        "These are not current 30-case LLM runs. "
        f"Config E successful_cases={_na(e.get('successful_cases'))}. "
        f"Config H1 successful_cases={_na(h1.get('successful_cases'))}. "
        f"Config H2 successful_cases={_na(h2.get('successful_cases'))}. "
        f"{answers.get('oasdiff_detects_changes_rag_misses') or ''} "
        f"{answers.get('kernector_downstream_impacts_oasdiff_cannot') or ''} "
        f"{answers.get('graphify_consumer_code') or ''} "
        f"{answers.get('combined_justified') or ''} "
        f"{answers.get('minimum_architecture') or ''}"
    ).strip()


def _combined_incremental_value(runs: dict[str, dict[str, dict[str, Any]]]) -> str:
    """Summarize H1/H2 combined Graphify and oasdiff runtime evidence."""
    h1 = _exploratory_run(runs, "H1")
    h2 = _exploratory_run(runs, "H2")
    e = _exploratory_run(runs, "E")
    if h1.get("measured") is True or h2.get("measured") is True:
        return (
            f"{CONFIG_DISPLAY_NAMES['E']} successful_cases="
            f"{e.get('successful_cases')}. "
            f"{CONFIG_DISPLAY_NAMES['H1']} label={h1.get('label')} "
            f"sample_size={h1.get('sample_size')} "
            f"successful_cases={h1.get('successful_cases')}. "
            f"{CONFIG_DISPLAY_NAMES['H2']} label={h2.get('label')} "
            f"sample_size={h2.get('sample_size')} "
            f"successful_cases={h2.get('successful_cases')}. "
            f"{_hybrid_shared_capability_text()} "
            "Runtime hybrids use a pets fixture pair labeled "
            "runtime_not_dataset. Dataset scoring stays blocked without "
            "same-contract OpenAPI revision pairs. Acceptance P/R/F1 stay null."
        )
    return (
        "Combined Graphify plus oasdiff value is not quantified "
        "(null / INCONCLUSIVE). H1 and H2 remain evaluation-only."
    )


def _citation_quality(
    comparison: dict[str, Any], runs: dict[str, dict[str, dict[str, Any]]]
) -> dict[str, Any]:
    """Return citation metrics without fabricating missing values."""
    a_row = comparison["configurations"]["A"]
    a_run = _exploratory_run(runs, "A")
    b_run = _exploratory_run(runs, "B")
    c_run = _exploratory_run(runs, "C")
    return {
        "config_a_citation_accuracy": a_row.get("citation_accuracy"),
        "config_a_claim_citation_valid": a_run.get("claim_citation_valid"),
        "config_a_claim_citation_total": a_run.get("claim_citation_total"),
        "config_a_citation_replay": a_run.get("citation_replay"),
        "config_b_citation_accuracy": b_run.get("citation_accuracy"),
        "config_b_claim_citation_valid": b_run.get("claim_citation_valid"),
        "config_b_claim_citation_total": b_run.get("claim_citation_total"),
        "config_c_citation_accuracy": c_run.get("citation_accuracy"),
        "config_c_claim_citation_valid": c_run.get("claim_citation_valid"),
        "config_c_claim_citation_total": c_run.get("claim_citation_total"),
        "config_d_citation_accuracy": None,
        "note": "Missing citation metrics stay null and are never zero-filled.",
    }


def _scenario_level_results(runs: dict[str, dict[str, dict[str, Any]]]) -> dict[str, Any]:
    """Return sanitized ShopNova scenario rows from exploratory C/A artifacts."""
    c_run = _exploratory_run(runs, "C")
    cases = []
    for case in c_run.get("cases") or []:
        if not isinstance(case, dict):
            continue
        cases.append(
            {
                "case_id": case.get("case_id"),
                "relationship_coverage": case.get("relationship_coverage"),
                "overlap_count": case.get("overlap_count"),
                "retrieved_count": case.get("retrieved_count")
                or case.get("graphify_hit_count"),
                "query_ms": case.get("query_ms") or case.get("graphify_elapsed_ms"),
                "impact_count": case.get("impact_count"),
                "citations_valid": case.get("citations_valid"),
                "query_truncated": case.get("query_truncated"),
                "rag_fallback_used": case.get("rag_fallback_used"),
                "latency_ms": case.get("latency_ms"),
            }
        )
    a_run = _exploratory_run(runs, "A")
    a_cases = []
    for case in a_run.get("cases") or []:
        if not isinstance(case, dict):
            continue
        a_cases.append(
            {
                "case_id": case.get("case_id"),
                "outcome": case.get("outcome"),
                "impact_count": case.get("impact_count"),
                "latency_ms": case.get("latency_ms"),
                "citations_valid": case.get("citations_valid"),
                "relationship_neighbor_coverage": case.get(
                    "relationship_neighbor_coverage"
                ),
            }
        )
    b_run = _exploratory_run(runs, "B")
    e_run = _exploratory_run(runs, "E")
    e_cases = []
    for case in e_run.get("cases") or []:
        if not isinstance(case, dict):
            continue
        e_cases.append(
            {
                "case_id": case.get("case_id"),
                "ok": case.get("ok"),
                "outcome": case.get("outcome"),
                "elapsed_ms": case.get("elapsed_ms"),
                "citations_valid": case.get("citations_valid"),
                "impact_count": case.get("impact_count"),
                "finding_count": case.get("finding_count"),
                "fail_closed": case.get("fail_closed"),
                "error": case.get("error"),
            }
        )
    return {
        "config_a_shopnova_cases": a_cases,
        "config_b_shopnova_cases": [
            {
                "case_id": case.get("case_id"),
                "a_coverage": case.get("a_coverage"),
                "c_coverage": case.get("c_coverage"),
                "fusion_coverage": case.get("fusion_coverage"),
                "impact_count": case.get("impact_count"),
                "citations_valid": case.get("citations_valid"),
                "graphify_hit_count": case.get("graphify_hit_count"),
                "query_truncated": case.get("query_truncated"),
                "latency_ms": case.get("latency_ms"),
            }
            for case in b_run.get("cases") or []
            if isinstance(case, dict)
        ],
        "config_c_shopnova_cases": cases,
        "config_e_shopnova_runtime_cases": e_cases,
        "acceptance_scores": None,
    }


def _load_history_overlay(relative: str) -> dict[str, Any]:
    """Load a preserved historical overlay when present."""
    path = OUT / "history" / relative
    if not path.is_file() and OUT != CANONICAL_OUT:
        path = CANONICAL_OUT / "history" / relative
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _historical_regression(runs: dict[str, dict[str, dict[str, Any]]]) -> dict[str, Any]:
    """Compare preserved historical A/B/C overlays with current post_fix runs."""
    previous = _load_history_overlay("previous_runs/phase2/A.json")
    historical_30 = _load_history_overlay("previous_runs/734_30case/A.json")
    pre_fix = {
        config: _load_history_overlay(f"previous_runs/postfix_baseline/{config}.json")
        for config in ("A", "B", "C")
    }
    current_a = _exploratory_run(runs, "A")
    current_b = _exploratory_run(runs, "B")
    current_c = _exploratory_run(runs, "C")

    def _cite_block(payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "sample_size": payload.get("sample_size"),
            "latency_p50_ms": payload.get("latency_p50_ms"),
            "latency_p95_ms": payload.get("latency_p95_ms"),
            "citation_accuracy": payload.get("citation_accuracy"),
            "claim_citation_valid": payload.get("claim_citation_valid"),
            "claim_citation_total": payload.get("claim_citation_total"),
            "query_truncated_cases": payload.get("query_truncated_cases"),
            "rag_fallback_used_cases": payload.get("rag_fallback_used_cases"),
            "mean_graphify_hits": payload.get("mean_graphify_hits"),
            "precision": None,
            "recall": None,
            "f1": None,
        }

    return {
        "previous_config_a": _cite_block(previous),
        "historical_734_30case_config_a": _cite_block(historical_30),
        "pre_postfix_baseline": {
            "A": _cite_block(pre_fix["A"]),
            "B": _cite_block(pre_fix["B"]),
            "C": _cite_block(pre_fix["C"]),
        },
        "current_config_a": {
            **_cite_block(current_a),
            "total_tokens": current_a.get("total_tokens"),
        },
        "current_post_fix": {
            "A": _cite_block(current_a),
            "B": _cite_block(current_b),
            "C": _cite_block(current_c),
        },
        "config_b_truncation_delta": {
            "before_query_truncated_cases": pre_fix["B"].get(
                "query_truncated_cases"
            ),
            "after_query_truncated_cases": current_b.get("query_truncated_cases"),
            "before_claim_citations": (
                f"{pre_fix['B'].get('claim_citation_valid')}/"
                f"{pre_fix['B'].get('claim_citation_total')}"
            ),
            "after_claim_citations": (
                f"{current_b.get('claim_citation_valid')}/"
                f"{current_b.get('claim_citation_total')}"
            ),
        },
    }


def _private_results_dir() -> Path | None:
    """Return the gitignored private results directory when metadata is local."""
    meta = _local_private_meta_path()
    if meta is None:
        return None
    return meta.parent / "results" / "733"


def _write_local_confidential_dashboards(dashboard: dict[str, Any]) -> None:
    """Write private and consolidated dashboards under gitignored private results."""
    results = _private_results_dir()
    if results is None:
        return
    results.mkdir(parents=True, exist_ok=True)
    private_c_path = results / "config_c_private.json"
    private_d_path = results / "config_d_private.json"
    private_payload = dict(dashboard)
    private_payload["dataset"] = "private_corpus"
    if private_c_path.is_file():
        private_c = json.loads(private_c_path.read_text(encoding="utf-8"))
        private_payload["graphify_incremental_value"] = (
            "Private corpus exploratory Graphify-primary relationship-neighbor "
            f"coverage mean={private_c.get('mean_relationship_neighbor_coverage')} "
            f"sample_size={private_c.get('sample_size')}. Acceptance P/R/F1 stay null."
        )
        private_payload["scenario_level_results"] = {
            "config_c_private_cases": [
                {
                    "case_id": case.get("case_id"),
                    "relationship_coverage": case.get("relationship_coverage"),
                    "overlap_count": len(case.get("overlap") or []),
                    "retrieved_count": len(case.get("graphify_retrieved_ids") or []),
                    "query_ms": case.get("query_ms"),
                }
                for case in private_c.get("cases") or []
                if isinstance(case, dict)
            ]
        }
    if private_d_path.is_file():
        private_d = json.loads(private_d_path.read_text(encoding="utf-8"))
        pairs = private_d.get("pairs") or {}
        private_payload["oasdiff_incremental_value"] = (
            "Private identical-pair Config D probes: "
            f"contract_a finding_count={((pairs.get('contract_a_identical') or {}).get('finding_count'))}; "
            f"contract_b finding_count={((pairs.get('contract_b_identical') or {}).get('finding_count'))}. "
            "Cross-contract combination is inapplicable. Acceptance P/R/F1 stay null."
        )
    private_blockers_path = results / "private_blockers.json"
    if private_blockers_path.is_file():
        private_payload["exact_blockers"] = json.loads(
            private_blockers_path.read_text(encoding="utf-8")
        )
    private_html = render_html(
        private_payload, title="Kernector Private Corpus Benchmark Dashboard"
    )
    consolidated = dict(dashboard)
    consolidated["dataset"] = "consolidated"
    consolidated["dataset_specific_comparisons"] = {
        "shopnova": dashboard.get("graphify_incremental_value"),
        "private_corpus": private_payload.get("graphify_incremental_value"),
        "note": "Local consolidated report. Do not commit.",
    }
    (results / "private_corpus_benchmark_dashboard.html").write_text(
        private_html if private_html.endswith("\n") else private_html + "\n",
        encoding="utf-8",
    )
    consolidated_html = render_html(
        consolidated, title="Kernector Consolidated Benchmark Dashboard"
    )
    (results / "consolidated_benchmark_dashboard.html").write_text(
        consolidated_html
        if consolidated_html.endswith("\n")
        else consolidated_html + "\n",
        encoding="utf-8",
    )


def _configuration_comparison(feature: dict[str, Any]) -> dict[str, Any]:
    configs = {cid: _null_metrics(row) for cid, row in CONFIG_ROWS.items()}
    subconfigs = {}
    matrix_status = feature.get("execution_status") or {}
    for cid, default_status in F_EXECUTION.items():
        subconfigs[cid] = {
            "id": cid,
            "name": COMPETITOR_PRODUCT_NAMES.get(
                cid, feature["competitors"][cid]["name"]
            ),
            "display_name": COMPETITOR_PRODUCT_NAMES.get(
                cid, feature["competitors"][cid]["name"]
            ),
            "execution_status": matrix_status.get(cid, default_status),
            "measured": False,
            "precision": None,
            "recall": None,
            "f1": None,
            "hands_on": "INCONCLUSIVE",
            "evidence_kind": "documented",
        }
    return {
        "unsupported_is_not_failure": True,
        "hands_on_status": "INCONCLUSIVE",
        "competitor_scope_note": (
            "Issue #733 text names F1–F10 while PROTOCOL and the harness "
            "registry keep F1–F14. F11–F14 are retained. Proposed issue-text "
            "correction is not applied in this report."
        ),
        "configurations": configs,
        "competitor_subconfigs": subconfigs,
    }


def build_artifacts() -> dict[str, Any]:
    """Load pinned inputs and build sanitized #733 artifact payloads.

    Returns:
        dict[str, Any]: In-memory artifacts keyed by output filename.
    """
    commit = _git_sha()
    shopnova = _read_json(SHOPNOVA_META)
    private_path = _private_meta_path()
    if private_path is None:
        raise ReportGenerationError("private corpus metadata unavailable locally")
    private = _allowlisted_private(_read_json(private_path))
    feature = _read_json(COMP / "feature_matrix.json")
    recs = _read_json(COMP / "market_entry_recommendations.json")
    evidence_text = (COMP / "EVIDENCE.md").read_text(encoding="utf-8")
    if feature.get("measured_benchmark_results") != "not_executed":
        raise ReportGenerationError("competitor measured results must stay not_executed")

    hashes = {
        "feature_matrix.json": _file_sha256(COMP / "feature_matrix.json"),
        "market_entry_recommendations.json": _file_sha256(
            COMP / "market_entry_recommendations.json"
        ),
        "EVIDENCE.md": _file_sha256(COMP / "EVIDENCE.md"),
        "benchmark_results.json": _file_sha256(HISTORY_734 / "benchmark_results.json"),
        "competitive_dashboard.html": _file_sha256(
            HISTORY_734 / "competitive_dashboard.html"
        ),
    }
    comparison = _apply_run_artifacts(
        _configuration_comparison(feature),
        _load_run_artifacts(),
    )
    runs = _load_run_artifacts()
    exploratory_executed = any(
        payload.get("measured") is True for payload in runs["exploratory"].values()
    )
    stats = {
        "precision_lower_bound": PROTOCOL_PRECISION,
        "recall_lower_bound": PROTOCOL_RECALL,
        "thresholds_relaxed": False,
        "precision": None,
        "recall": None,
        "f1": None,
        "ci95_precision": None,
        "ci95_recall": None,
        "sample_size": 0,
        "status": "INCONCLUSIVE",
        "eligible_core": 0,
    }
    manifest = {
        "issue": 733,
        "phase": REPORT_PHASE,
        "report_version": REPORT_VERSION,
        "issue_completion": "open",
        "phase1_is_not_issue_completion": True,
        "generator": "generate_733_report.py",
        "generated_from_commit": commit,
        "acceptance_status": "INCONCLUSIVE",
        "created_for_issue": "#733",
        "spike_issue": "#734",
        "eligible_core": 0,
        "dual_review_capacity": False,
        "gt_freeze_id": None,
        "model_prompt_freeze_status": "unfrozen",
        "dependencies": {
            "608": "closed",
            "734": "closed",
            "735": "closed",
            "736": "closed",
            "737": "closed",
            "738": "closed",
        },
        "shopnova": {
            "corpus_sha256": shopnova["corpus_sha256"],
            "approved_corpus_sha256": shopnova["approved_corpus_sha256"],
            "integrity_status": shopnova["integrity_status"],
            "document_count": shopnova.get("document_count")
            or shopnova.get("ticket_count"),
        },
        "private_corpus": private,
        "protocol_gates": {
            "precision_lower_bound": PROTOCOL_PRECISION,
            "recall_lower_bound": PROTOCOL_RECALL,
            "thresholds_relaxed": False,
        },
        "input_hashes": hashes,
        "config_eligibility": {
            cid: comparison["configurations"][cid]["status"] for cid in CONFIG_ROWS
        },
    }
    execution = {
        "phase": REPORT_PHASE,
        "measured_runs_executed": exploratory_executed,
        "acceptance_status": "INCONCLUSIVE",
        "modes": {
            "exploratory": {
                "executed": exploratory_executed,
                "acceptance_grade": False,
            },
            "acceptance": {
                "executed": False,
                "status": "INCONCLUSIVE",
                "acceptance_grade": False,
            },
        },
        "configurations": {
            cid: {
                "status": comparison["configurations"][cid]["status"],
                "measured": comparison["configurations"][cid]["measured"],
                "precision": comparison["configurations"][cid]["precision"],
                "recall": comparison["configurations"][cid]["recall"],
                "f1": comparison["configurations"][cid]["f1"],
            }
            for cid in CONFIG_ROWS
        },
    }
    failures = {
        "status": "INCONCLUSIVE",
        "patterns": [
            "eligible_core=0 prevents acceptance scoring",
            "corpus hash drift awaiting reapproval",
            "dual reviewers unassigned",
            "Graphify product fusion blocked; adapter owned by #731",
            "D/E harness wired; dataset same-contract OpenAPI revision pairs still required",
            "Config G stub fail-closed",
            "competitor hands-on access unavailable",
            "Config A/B/C exploratory ShopNova probes may be measured; P/R/F1 remain null",
            "Private corpus Config A inference is unauthorized for OpenRouter; local reports stay gitignored",
            "Config A citation validation failed closed on confirmed findings",
            "Historical Config E/H1/H2 runs did not provide oasdiff findings to the model",
            "Config E dataset scoring remains blocked: ShopNova and private corpus have zero same-contract revision pairs",
            "Config G / G+oasdiff remain fail-closed: Claude Code CLI missing and live adapter unwired",
            "t61u LLM rerun of A/B/C/E/H1/H2 blocked: OPENROUTER_API_KEY unset",
            "t61u Graphify retrieval precision remains near 3 percent; Graphify decision DEFER",
            "t61u product OpenAPI ingest remains 1/5 public pairs; seven specs independently invalid",
            "t61u production oasdiff mapper unchanged; eval.compat.v2 is evaluation-only",
            "t76u Graphify native workflow scored below current Kernector integration; Graphify decision DEFER",
            "t76u LLM rerun of A/B/C/H1/H2 blocked: OPENROUTER_API_KEY unset",
            "t76u required-edge construction coverage 5/11; JS-to-Python and hooks registration edges missing",
            "t81u semantic extraction did not recover the six missing required edges; coverage remains 5/11",
            "t81u documented native agent workflow scored below GV3; Graphify remains DEFER",
            (
                "t103u DeepSeek rerun measured Config A/B/C/E/H1/H2; Graphify-primary Config C produced 0 impacts"
                if _t103u_summary()
                else "t81u LLM rerun of A/B/C/H1/H2 blocked: frozen openai/gpt-5-mini chat HTTP 403 Terms of Service"
            ),
            (
                "t137u post-merge DeepSeek rerun measured Config A/B/C/E/H1/H2; Graphify-primary Config C produced 0 impacts"
                if _t137u_summary()
                else "t137u post-merge DeepSeek rerun pending"
            ),
            "t81u owner hash approval pending; dual-review worksheets remain header-only",
            (
                "t103u native Graphify DeepSeek-via-OpenRouter is NOT_SUPPORTED; GV1 LLM-free baseline retained"
                if _t103u_summary()
                else "t81u GV7/GV8 remained blocked pending a working chat model"
            ),
            (
                "t137u native Graphify official Ollama backend uses qwen2.5-coder:7b; OpenRouter is NOT_SUPPORTED"
                if _t137u_summary()
                else "t137u native Graphify qwen extract pending"
            ),
        ],
    }
    trace = {
        "issue": 733,
        "phase": REPORT_PHASE,
        "criteria": [
            {
                "criterion": name,
                "phase1_status": phase1,
                "issue_733_status": issue_status,
            }
            for name, phase1, issue_status in ORIGINAL_ACS
        ],
    }
    unblock = {
        "phase": REPORT_PHASE,
        "owner_decisions_pending": [
            "reapprove or reject ShopNova and private corpus hashes",
            "assign two independent reviewers and an adjudication owner",
            "approve a snapshot method or declare historical revisions unreconstructable",
            "authorize dual review and GT freeze, or keep acceptance INCONCLUSIVE",
            "authorize exploratory ShopNova/private runs, including private OpenAPI local use",
            "supply same-contract baseline/candidate OpenAPI revision pairs",
            "provide OpenRouter credentials, start Docker, and pull the pinned oasdiff image",
            "authorize Graphify MCP for evaluation-only B/C and/or G",
            "authorize Claude Code + Jira MCP for Config G",
            "authorize competitor tenant access per F1-F14",
        ],
        "items": {
            "U1": {
                "title": "Corpus hash reapproval",
                "phase1_status": "BLOCKED",
                "owner": "dataset owner",
            },
            "U2": {
                "title": "Dual-reviewer assignment",
                "phase1_status": "BLOCKED",
                "owner": "dataset owner",
            },
            "U3": {
                "title": "Planning snapshots, ground truth, freeze",
                "phase1_status": "BLOCKED",
                "owner": "evaluation operator",
            },
            "U4": {
                "title": "Graphify readiness for Config B/C",
                "phase1_status": "BLOCKED",
                "owner": "#731 owner",
            },
            "U5": {
                "title": "Harness wiring for Config D/E",
                "phase1_status": "BLOCKED",
                "phase2_status": "HARNESS_WIRED_RUNTIME_BLOCKED",
                "owner": "evaluation operator",
            },
            "U6": {
                "title": "Config G / G+oasdiff execution readiness",
                "phase1_status": "BLOCKED",
                "owner": "evaluation operator",
            },
            "U7": {
                "title": "Competitor hands-on access",
                "phase1_status": "BLOCKED",
                "owner": "owner",
            },
        },
    }
    continuation = {
        "issue": 733,
        "report_version": REPORT_VERSION,
        "phase": REPORT_PHASE,
        "same_deliverable_directory": "data/eval/spikes/734/deliverables/733",
        "canonical_dashboard": (
            "data/eval/spikes/734/deliverables/733/comparative_dashboard.html"
        ),
        "artifact_layout": dict(ARTIFACT_RELPATHS),
        "generator": "generate_733_report.py",
        "do_not_close_issue": True,
        "history_path": "data/eval/spikes/734/deliverables/733/history",
    }
    dashboard = {
        "phase": REPORT_PHASE,
        "report_version": REPORT_VERSION,
        "missing_measurement_label": "N/A",
        "sections": list(REQUIRED_SECTIONS),
        "configuration_overview": _configuration_overview(),
        "glossary": _glossary(),
        "manifest": manifest,
        "configuration_comparison": comparison,
        "statistical_analysis": stats,
        "heatmap": _heatmap(feature),
        "graphify_incremental_value": _graphify_incremental_value(runs),
        "oasdiff_incremental_value": _oasdiff_incremental_value(runs),
        "combined_incremental_value": _combined_incremental_value(runs),
        "cross_source_impact": (
            "Cross-source impact detection acceptance scores remain null. "
            f"{CONFIG_DISPLAY_NAMES['C']} exploratory Graphify retrieval versus "
            "Jira relationship neighbors is recorded when present. Documented "
            "competitor claims are not measured results."
        ),
        "architectural_complexity": (
            (
                "t143u current Graphify decision: DEFER. "
                "t143u current oasdiff decision: IMPROVE. "
                "t143u RAG decision: RETAIN. "
                "t143u combined architecture: DEFER. "
                "t153u evidence-contract diagnostics are current and evaluation-only. "
                "GraphRAG approach remains INCONCLUSIVE. "
                "Historical t137u combined architecture RETAIN is recorded only "
                "in History."
            )
            if _t143u_summary()
            else (
                "t137u current Graphify decision: "
                f"{(_t137u_summary() or {}).get('graphify_decision') or 'DEFER'}. "
                "t137u current oasdiff decision: "
                f"{(_t137u_summary() or {}).get('oasdiff_decision') or 'IMPROVE'}. "
                "t137u RAG decision: "
                f"{(_t137u_summary() or {}).get('rag_decision') or 'RETAIN'}. "
                "t137u combined architecture: "
                f"{(_t137u_summary() or {}).get('combined_architecture_decision') or 'RETAIN'}. "
                "GraphRAG approach remains "
                f"{(_t137u_summary() or {}).get('graphrag_approach') or 'INCONCLUSIVE'}. "
            )
            if _t137u_summary()
            else (
                "t103u current Graphify decision: "
                f"{(_t103u_summary() or {}).get('graphify_decision') or 'DEFER'}. "
                "t103u current oasdiff decision: "
                f"{(_t103u_summary() or {}).get('oasdiff_decision') or 'IMPROVE'}. "
                "GraphRAG approach remains "
                f"{(_t103u_summary() or {}).get('graphrag_approach') or 'INCONCLUSIVE'}. "
            )
            if _t103u_summary()
            else (
                "Graphify decision: IMPROVE. oasdiff decision: REASSESS. "
                "t61u current Graphify decision: DEFER. t61u current oasdiff "
                "decision: IMPROVE. "
            )
        )
        + (
            "Historical markers: Graphify decision IMPROVE; oasdiff decision "
            "REASSESS. t61u Graphify decision: DEFER. t61u oasdiff decision: "
            "IMPROVE. t76u investigation completed: Graphify remains "
            "DEFER. t81u remaining validation: Graphify stays "
            f"{(_t81u_summary() or {}).get('graphify_decision') or 'DEFER'}; "
            "GraphRAG approach remains "
            f"{(_t81u_summary() or {}).get('graphrag_approach') or 'INCONCLUSIVE'}. "
            "Minimum effective architecture: retain existing "
            "RAG (Config A). Graphify-assisted Config B and Graphify-primary "
            "Config C stay evaluation-only. Do not implement production "
            "Graphify under #731. oasdiff eval.compat.v2 stays evaluation-only "
            "until owner approval amends ADR 0021. oasdiff is useful for "
            "contract diffs when a valid revision pair exists, and is not a "
            "replacement for Kernector downstream impact analysis. Acceptance "
            "status remains INCONCLUSIVE."
        ),
        "evidence_coverage": (
            "Evidence coverage remains documentation-based for competitors. "
            "Hands-on competitor results are INCONCLUSIVE. Missing measurements "
            "display as N/A."
        ),
        "citation_quality": _citation_quality(comparison, runs),
        "scenario_level_results": _scenario_level_results(runs),
        "historical_regression": _historical_regression(runs),
        "exact_blockers": {
            cid: comparison["configurations"][cid].get("blocker") for cid in CONFIG_ROWS
        },
        "evidence_separation": {
            "measured": "Exploratory run artifacts with measured=true; acceptance P/R/F1 stay null.",
            "exploratory": "Current ShopNova/private probes are exploratory and not acceptance-grade.",
            "documented": "Competitor F1-F14 matrix remains documentation evidence; measured_benchmark_results=not_executed.",
            "hypotheses": "SaaS versus Open Source + Consulting positioning still requires customer validation.",
        },
        "saas_vs_oss_consulting": (
            "Technical evidence currently supports an inconclusive commercial "
            "split. Kernector RAG exploratory runs exist. Graphify-primary "
            "retrieval is insufficient as a RAG replacement on relationship "
            "coverage. oasdiff detects contract diffs when a revision pair "
            "exists. SaaS versus Open Source + Consulting still requires "
            "customer validation."
        ),
        "competitive_differentiation": (
            "Hands-on competitor comparison is INCONCLUSIVE without authorized "
            "tenant access. Documentation evidence is kept separate. Remaining "
            "gaps: frozen dual-reviewed ground truth, dataset revision pairs, "
            "live Config G session, and private-corpus authorized inference."
        ),
        "dataset_specific_comparisons": (
            "ShopNova exploratory measurements are included here. Private corpus "
            "exploratory numbers stay in local reports and are omitted from "
            "committed artifacts except allowlisted metadata."
        ),
        "roadmap": (
            "Roadmap items link to existing backlog #734, #608, #731, #725, and "
            "#343 without changing priorities. Recommendations refer to "
            f"{CONFIG_DISPLAY_NAMES['A']}, Graphify-assisted and Graphify-primary "
            "paths, oasdiff configurations, external competitors, and the "
            "external toolchain."
        ),
        "market_entry_candidate_count": len(recs.get("candidates") or []),
        "evidence_log_present": "F13" in evidence_text,
    }
    a_run = _exploratory_run(runs, "A")
    b_run = _exploratory_run(runs, "B")
    c_run = _exploratory_run(runs, "C")
    d_run = _exploratory_run(runs, "D")
    e_run = _exploratory_run(runs, "E")
    h1_run = _exploratory_run(runs, "H1")
    h2_run = _exploratory_run(runs, "H2")
    dashboard["executive_summary"] = (
        "Overall decision: INCONCLUSIVE. Acceptance-grade P/R/F1 stay null "
        "(no frozen dual-reviewed ground truth). "
        f"A exploratory impacts={_na(_impact_total(a_run))} "
        f"citations={_na(a_run.get('claim_citation_valid'))}/"
        f"{_na(a_run.get('claim_citation_total'))} "
        f"latency_p50_ms={_na(a_run.get('latency_p50_ms'))}. "
        f"B exploratory impacts={_na(_impact_total(b_run))} "
        f"citations={_na(b_run.get('claim_citation_valid'))}/"
        f"{_na(b_run.get('claim_citation_total'))} "
        f"mean_graphify_hits={_na(b_run.get('mean_graphify_hits'))} "
        f"query_truncated_cases={_na(b_run.get('query_truncated_cases'))}. "
        f"C exploratory impacts={_na(_impact_total(c_run))} "
        f"citations={_na(c_run.get('claim_citation_valid'))}/"
        f"{_na(c_run.get('claim_citation_total'))} "
        f"mean_graphify_hits={_na(c_run.get('mean_graphify_hits'))} "
        f"rag_fallback_used_cases={_na(c_run.get('rag_fallback_used_cases'))} "
        f"graphify_only_retrieval_cases="
        f"{_na(c_run.get('graphify_only_retrieval_cases'))} "
        f"residual_rag_cases={_na(c_run.get('residual_rag_cases'))}. "
        "Do not conclude Graphify benefit from citation percentages or hit "
        "counts alone. t61u Graphify decision: DEFER. t61u oasdiff decision: "
        "IMPROVE. Best non-diagnostic Graphify variant is G3. G6 is faster "
        "but selected-evidence F1 is lower than G3. O3 eval.compat.v2 "
        "classifies historical t61u controlled 28/28 as History only. Current "
        "t143u evaluation-side overlay and production ADR 0021 mapping remain "
        "distinct. Acceptance remains INCONCLUSIVE. Issue #733 stays open."
    )
    pre_b = _load_history_overlay("previous_runs/postfix_baseline/B.json")
    pre_trunc = pre_b.get("query_truncated_cases")
    dashboard["graphify_truncation_analysis"] = (
        f"Config B query_truncated_cases before={_na(pre_trunc)} "
        f"after_current_rerun={_na(b_run.get('query_truncated_cases'))} "
        f"of sample_size={_na(b_run.get('sample_size'))}. "
        f"Config C query_truncated_cases={_na(c_run.get('query_truncated_cases'))}; "
        f"rag_fallback_used_cases={_na(c_run.get('rag_fallback_used_cases'))}. "
        "Prior exploratory B truncated 29/30 ShopNova queries under unbounded "
        "Graphify hit packing into the shared assemble budget. Mitigation "
        "(eval-only): select_graphify_evidence relevance ranking against a "
        "dedicated graphify lane cap (assemble/relationship/graphify shares) "
        "— not a larger context window. Current exploratory B/C report "
        f"query_truncated_cases={_na(b_run.get('query_truncated_cases'))}/"
        f"{_na(c_run.get('query_truncated_cases'))}. Historical overlays are "
        "preserved under history/previous_runs/postfix_baseline/."
    )
    dashboard["graphify_rca"] = _graphify_rca_text()
    dashboard["graphify_capability_comparison"] = _t76u_capability_table()
    dashboard["graphify_native_investigation"] = _t76u_native_investigation()
    dashboard["graphify_t81u_validation"] = _t81u_validation()
    dashboard["graphify_t103u_validation"] = _t103u_validation()
    dashboard["graphify_t137u_validation"] = _t137u_validation()
    t143u = _t143u_summary()
    graphify_diag = _rca_json("t143u_graphify_diagnostics.json")
    dashboard["graphify_t143u_current"] = {
        "run_id": compact_run_id(
            str(t143u.get("generated_at") or ""),
            _git_sha(),
            label="t143u",
        ),
        "run_label": t143u.get("run_label") or "t143u",
        "generated_at": t143u.get("generated_at"),
        "commit_sha": _git_sha(),
        "dataset_version": "shopnova.v1",
        "dataset_sha256": (
            (_optional_json(SHOPNOVA_META).get("corpus_sha256"))
        ),
        "configuration": "evaluation-only Graphify variants G5/G7/G8 plus native Graphify",
        "tool_version": "graphify 0.9.130",
        "evaluation_mode": "DIAGNOSTIC",
        "sample_size": 15,
        "evidence_category": "DIAGNOSTIC",
        "ground_truth_approval_status": "draft",
        "held_out_scores": (graphify_diag.get("held_out_scores") or {}),
        "framework_relationship_coverage": (
            (graphify_diag.get("framework_enrichment") or {}).get("coverage")
        ),
        "native_hooks_links": (
            (graphify_diag.get("native_graphify") or {}).get("hooks_py_links")
            if (graphify_diag.get("native_graphify") or {}).get("hooks_py_links")
            is not None
            else (graphify_diag.get("native_hooks") or {}).get("hooks_py_links")
        ),
        "config_c_diagnosis": {
            **(_rca_json("t143u_config_c_diagnosis.json") or {}),
            "source_run_note": (
                "t143u diagnosis of historical t137u Config C artifacts. "
                "LLM configurations were not rerun."
            ),
        },
        "note": (
            "Graphify file-retrieval F1 is not Change Impact F1. t137u LLM "
            "scores remain historical. Semantic Graphify extract was not rerun."
        ),
    } if t143u else {}
    dashboard["oasdiff_rca"] = _oasdiff_rca_text()
    dashboard["citation_grounding_diagnostics"] = {
        "A": {
            "claim_citation_valid": a_run.get("claim_citation_valid"),
            "claim_citation_total": a_run.get("claim_citation_total"),
            "citation_accuracy": a_run.get("citation_accuracy"),
        },
        "B": {
            "claim_citation_valid": b_run.get("claim_citation_valid"),
            "claim_citation_total": b_run.get("claim_citation_total"),
            "citation_accuracy": b_run.get("citation_accuracy"),
        },
        "C": {
            "claim_citation_valid": c_run.get("claim_citation_valid"),
            "claim_citation_total": c_run.get("claim_citation_total"),
            "citation_accuracy": c_run.get("citation_accuracy"),
        },
        "fail_closed_rules": [
            "missing evidence_refs rejected",
            "unresolved citations rejected",
            "kind/target semantic mismatch rejected",
            "sole self-citation rejected after semantic checks",
        ],
        "note": (
            "Acceptance P/R/F1 remain null. Exploratory citation rates are not "
            "ground-truth Precision. Validator must not be weakened to inflate scores."
        ),
    }
    t153u = _t153u_summary()
    dashboard["t153u_evidence_diagnostics"] = {
        "run_label": t153u.get("run_label") or "t153u",
        "generated_at": t153u.get("generated_at"),
        "evaluation_mode": "TARGETED_DIAGNOSTIC",
        "evidence_category": "DIAGNOSTIC",
        "review_status": t153u.get("review_status"),
        "ground_truth_frozen": t153u.get("ground_truth_frozen"),
        "llm_rerun": t153u.get("llm_rerun"),
        "a_h2_matrix_rerun": t153u.get("a_h2_matrix_rerun"),
        "config_c_total_impacts": t153u.get("config_c_total_impacts"),
        "config_c_mean_graphify_hits": t153u.get("config_c_mean_graphify_hits"),
        "valid_code_claim_survived_corrected_contract": t153u.get(
            "valid_code_claim_survived_corrected_contract"
        ),
        "jira_claim_from_code_evidence_rejected": t153u.get(
            "jira_claim_from_code_evidence_rejected"
        ),
        "root_cause": _rca_json("t153u_config_c_root_cause.json"),
        "citation_diagnostics": _rca_json("t153u_citation_diagnostics.json"),
        "review_readiness": _rca_json("t153u_review_readiness.json"),
        "evaluation_layers": t153u.get("evaluation_layers"),
        "next_comparative_benchmark_readiness": t153u.get(
            "next_comparative_benchmark_readiness"
        ),
        "note": (
            "t153u current evidence-contract diagnostics are separate from "
            "historical t143u Graphify file-retrieval measurements. Config C "
            "zero impacts originate from the incompatible production "
            "evidence/prediction contract. Valid code-dependency claims can "
            "survive the evaluation-only contract. L2 success is not L3 "
            "capability. Ground Truth remains unfrozen at REVIEW_READY."
        ),
    } if t153u else {}
    diagnosis = _rca_json("public_openapi_diagnosis.json")
    controlled = _rca_json("real_api_controlled_changes_summary.json")
    t143u_controlled = _rca_json("t143u_oasdiff_controlled_score.json")
    if t143u_controlled:
        controlled = {
            **controlled,
            "executed": t143u_controlled.get("executed"),
            "matched_expected": t143u_controlled.get("evaluation_exact_matches"),
            "production_matched_expected": t143u_controlled.get(
                "production_exact_matches"
            ),
            "binary_metrics": t143u_controlled.get("binary_metrics"),
            "metric_distinctions": t143u_controlled.get("metric_distinctions"),
            "note": t143u_controlled.get("note"),
            "classification_mismatches": t143u_controlled.get("mismatches") or [],
        }
    cli = _rca_json("oasdiff_cli_standalone.json")
    replay = _rca_json("historical_replay_summary.json")
    prompt_only = _rca_json("prompt_only_a_replay.json")
    catalog_a = _rca_json("catalog_a_replay.json")
    sole_target_a = _rca_json("sole_target_a_replay.json")
    sole_target_b = _rca_json("sole_target_b_replay.json")
    sole_target_c = _rca_json("sole_target_c_replay.json")
    dashboard["latest_execution_status"] = {
        "issue": 733,
        "issue_completion": "open",
        "acceptance_status": "INCONCLUSIVE",
        "eligible_core": 0,
        "canonical_dashboard": (
            "data/eval/spikes/734/deliverables/733/comparative_dashboard.html"
        ),
        "evidence_categories": [
            "EXPLORATORY",
            "DIAGNOSTIC",
            "REAL_API_CONTROLLED_CHANGES",
            "RUNTIME_ONLY",
            "BLOCKED",
            "NOT_APPLICABLE",
        ],
        "attempted": 15,
        "successful": 15,
        "failed": 0,
        "blocked": 0,
        "not_applicable": 0,
        "oasdiff_controlled": {
            "attempted": 38,
            "successful": 28,
            "failed": 0,
            "blocked": 0,
            "not_applicable": 10,
        },
        "historical_t137u_llm_runs": "not rerun in t143u",
        "note": (
            "Acceptance-grade Precision/Recall/F1 stay null until frozen "
            "dual-reviewed ground truth exists. Diagnostic scores are not "
            "acceptance-grade. t143u targeted improvements completed; Graphify "
            "remains DEFER. Combined architecture remains DEFER. Attempted, "
            "successful, failed, and blocked counts are recorded separately."
        ),
    }
    g1_standalone = _t61u_variant_row("g1")
    native_t143u = ((graphify_diag.get("held_out_scores") or {}).get("native_graphify") or {})
    dashboard["graphify_standalone_evaluation"] = {
        "evidence_category": "DIAGNOSTIC",
        "variant": "native_graphify" if native_t143u else "G1",
        "score_split": "held_out",
        "run_id": compact_run_id(
            str(t143u.get("generated_at") or ""),
            _git_sha(),
            label="t143u",
        )
        if native_t143u
        else None,
        "generated_at": t143u.get("generated_at") if native_t143u else None,
        "commit_sha": _git_sha(),
        "dataset_version": "shopnova.v1",
        "dataset_sha256": _optional_json(SHOPNOVA_META).get("corpus_sha256"),
        "configuration": "official native Graphify AST query",
        "tool_version": "graphify 0.9.130",
        "evaluation_mode": "DIAGNOSTIC",
        "sample_size": native_t143u.get("sample_size") or 15,
        "ground_truth_approval_status": "draft",
        "retrieval_precision": (
            native_t143u.get("precision")
            if native_t143u
            else g1_standalone.get("held_out_retrieval_precision")
        ),
        "retrieval_recall": (
            native_t143u.get("recall")
            if native_t143u
            else g1_standalone.get("held_out_retrieval_recall")
        ),
        "retrieval_f1": (
            native_t143u.get("f1")
            if native_t143u
            else g1_standalone.get("held_out_retrieval_f1")
        ),
        "retrieval_fp": (
            native_t143u.get("false_positive")
            if native_t143u
            else g1_standalone.get("held_out_retrieval_fp")
        ),
        "retrieval_fn": (
            native_t143u.get("false_negative")
            if native_t143u
            else g1_standalone.get("held_out_retrieval_fn")
        ),
        "mean_hit_count": (
            native_t143u.get("mean_hit_count")
            if native_t143u
            else g1_standalone.get("held_out_retrieval_mean_hit_count")
        ),
        "mean_elapsed_ms": (
            native_t143u.get("mean_elapsed_ms")
            if native_t143u
            else g1_standalone.get("held_out_retrieval_mean_elapsed_ms")
        ),
        "selected_f1": g1_standalone.get("held_out_selected_f1") if not native_t143u else None,
        "note": (
            "Standalone Graphify diagnostic labels are single-author source "
            "review, not frozen dual-reviewed ground truth. More retrieved "
            "nodes are not treated as an improvement. Current scores are the "
            "t143u native Graphify held-out diagnostic artifact. Historical "
            "t61u G1 scores remain in the variant comparison History payload."
            if native_t143u
            else (
                "Standalone Graphify diagnostic labels are single-author source "
                "review, not frozen dual-reviewed ground truth. More retrieved "
                "nodes are not treated as an improvement. Current scores are the "
                "t61u G1 held-out diagnostic artifact."
            )
        ),
    }
    dashboard["oasdiff_standalone_evaluation"] = {
        "evidence_category": "DIAGNOSTIC",
        "successful_pairs": cli.get("successful_pairs"),
        "pair_count": cli.get("pair_count"),
        "precision": cli.get("precision"),
        "recall": cli.get("recall"),
        "missed_contract_changes": cli.get("missed_contract_changes"),
        "incorrect_classifications": cli.get("incorrect_classifications"),
        "cli_executed_pairs": cli.get("successful_pairs"),
        "valid_historical_pairs_for_accuracy": 1,
        "invalid_historical_pairs": 4,
        "historical_f1": None,
        "note": (
            "Standalone CLI detection can succeed while mapped classification "
            "stays non_breaking or unknown. Engine severity is not API "
            "compatibility. CLI execution of 5/5 public pairs is not accuracy "
            "scoring. Valid historical pairs for accuracy are 1/5. Historical "
            "F1 is undefined because no valid positive label exists."
        ),
    }
    dashboard["openapi_normalization"] = {
        "evidence_category": "DIAGNOSTIC",
        "failed_product_normalizations": diagnosis.get("failed_product_normalizations"),
        "kernector_defect_candidates": diagnosis.get("kernector_defect_candidates") or [],
        "product_pairs": {
            "pair_count": (diagnosis.get("product_pairs") or {}).get("pair_count"),
            "ingest": [
                {
                    "pair_id": pair.get("pair_id"),
                    "ingest_ok": pair.get("ingest_ok"),
                    "blocked_reason": pair.get("blocked_reason"),
                }
                for pair in ((diagnosis.get("product_pairs") or {}).get("pairs") or [])
            ],
        },
        "note": diagnosis.get("note"),
    }
    dashboard["graphify_variant_comparison"] = _t61u_variant_comparison()
    dashboard["graphify_versus_deterministic"] = _t61u_graphify_vs_deterministic()
    dashboard["oasdiff_variant_comparison"] = _t61u_oasdiff_comparison()
    dashboard["t137u_oasdiff_diagnostics"] = {
        "historical": _rca_json("t137u_oasdiff_historical_score.json"),
        "identity": _rca_json("t137u_oasdiff_identity_score.json"),
        "controlled": _rca_json("t137u_oasdiff_controlled_score.json"),
        "invalid_inclusive_diagnostic": _rca_json(
            "t137u_oasdiff_historical_score_invalid_inclusive.json"
        ),
        "note": (
            "Historical t137u independent oasdiff diagnostics. Exact "
            "classification was 24/28. Binary breaking-change accuracy was "
            "26/28. Binary breaking-change F1 was 90.91%. Valid historical "
            "pairs were 1/5. Historical F1 is undefined because no valid "
            "positive label exists. This block is History-only."
        ),
    }
    t143u_oasdiff = _rca_json("t143u_oasdiff_controlled_score.json")
    dashboard["t143u_oasdiff_current"] = {
        "run_id": compact_run_id(
            str(t143u_oasdiff.get("generated_at") or ""),
            _git_sha(),
            label="t143u",
        ),
        "run_label": "t143u",
        "generated_at": t143u_oasdiff.get("generated_at"),
        "commit_sha": _git_sha(),
        "dataset_version": "private controlled mutations local-only",
        "dataset_sha256": {
            item.get("alias"): item.get("sha256")
            for item in (
                (_rca_json("real_api_controlled_changes_summary.json").get("originals") or [])
            )
            if item.get("alias") and item.get("sha256")
        },
        "configuration": "eval.compat.v2 plus independent structural docs_only",
        "tool_version": "oasdiff docker tufin/oasdiff:v1.44.0 stored findings",
        "evaluation_mode": "REAL_API_CONTROLLED_CHANGES",
        "sample_size": t143u_oasdiff.get("executed"),
        "evidence_category": "REAL_API_CONTROLLED_CHANGES",
        "ground_truth_approval_status": "draft",
        "production_exact_matches": t143u_oasdiff.get("production_exact_matches"),
        "evaluation_exact_matches": t143u_oasdiff.get("evaluation_exact_matches"),
        "binary_metrics": t143u_oasdiff.get("binary_metrics"),
        "metric_distinctions": t143u_oasdiff.get("metric_distinctions"),
        "production_mapping": "adr_0021_unchanged",
        "downstream": {
            "package_status": (
                _rca_json("t143u_consumer_traceability.json").get("package_status")
            ),
            "synthetic_pets_attached_to_shopnova": (
                _rca_json("t143u_consumer_traceability.json").get(
                    "synthetic_pets_attached_to_shopnova"
                )
            ),
            "records": [
                {
                    "alias": item.get("alias"),
                    "consumer_hit_count": item.get("consumer_hit_count"),
                    "downstream_impact": item.get("downstream_impact"),
                    "reason": item.get("reason"),
                }
                for item in (
                    _rca_json("t143u_consumer_traceability.json").get("records") or []
                )
            ],
            "note": _rca_json("t143u_consumer_traceability.json").get("note"),
        },
        "note": (
            "Current t143u evaluation-side exact classification is "
            f"{t143u_oasdiff.get('evaluation_exact_matches')}/"
            f"{t143u_oasdiff.get('executed')}. Production ADR 0021 mapping "
            f"remains {t143u_oasdiff.get('production_exact_matches')}/"
            f"{t143u_oasdiff.get('executed')}. Historical t137u exact "
            "classification was 24/28, binary accuracy 26/28, and binary F1 "
            "90.91%. " + str(t143u_oasdiff.get("note") or "")
        ),
    } if t143u_oasdiff else {}
    dashboard["oasdiff_classification_improvements"] = (
        _t61u_oasdiff_classification_improvements()
    )
    dashboard["previous_versus_current"] = _t61u_previous_versus_current()
    dashboard["ground_truth_evaluation"] = _t61u_ground_truth_evaluation()
    dashboard["architecture_decision_matrix"] = _t61u_architecture_matrix()
    dashboard["diagnostic_prf"] = _t61u_diagnostic_prf()
    dashboard["resource_consumption"] = _t61u_resource_consumption()
    dashboard["failure_analysis"] = _t61u_failure_analysis()
    dashboard["oasdiff_classification"] = {
        "evidence_category": "REAL_API_CONTROLLED_CHANGES",
        "scenario_count": controlled.get("scenario_count"),
        "executed": controlled.get("executed"),
        "matched_expected": controlled.get("matched_expected"),
        "production_matched_expected": controlled.get("production_matched_expected"),
        "not_applicable": controlled.get("not_applicable"),
        "blocked": controlled.get("blocked"),
        "downstream_impact": controlled.get("downstream_impact"),
        "binary_metrics": controlled.get("binary_metrics"),
        "metric_distinctions": controlled.get("metric_distinctions"),
        "mismatches": controlled.get("classification_mismatches") or [],
        "note": (
            (
                "Current t143u evaluation-side exact classification is "
                f"{controlled.get('matched_expected')}/{controlled.get('executed')}. "
                "Production ADR 0021 exact classification remains "
                f"{controlled.get('production_matched_expected')}/"
                f"{controlled.get('executed')}. Historical t137u exact "
                "classification was 24/28. Binary breaking-change accuracy "
                "and F1 are distinct from exact classification. "
            )
            if controlled.get("production_matched_expected") is not None
            else ""
        )
        + str(controlled.get("note") or ""),
    }
    dashboard["citation_grounding_replay"] = replay
    if prompt_only:
        dashboard["citation_grounding_prompt_only_a"] = prompt_only
    if catalog_a:
        dashboard["citation_grounding_catalog_a"] = catalog_a
    if sole_target_a:
        dashboard["citation_grounding_sole_target_a"] = sole_target_a
    if sole_target_b:
        dashboard["citation_grounding_sole_target_b"] = sole_target_b
    if sole_target_c:
        dashboard["citation_grounding_sole_target_c"] = sole_target_c
    dashboard["deh_comparison"] = (
        f"D (standalone oasdiff): measured={_na(d_run.get('measured'))} "
        f"label={_na(d_run.get('label'))} "
        f"finding_count={_na(d_run.get('finding_count'))} "
        f"sample_size={_na(d_run.get('sample_size'))}. "
        f"E (oasdiff+RAG): measured={_na(e_run.get('measured'))} "
        f"label={_na(e_run.get('label'))} "
        f"sample_size={_na(e_run.get('sample_size'))}. "
        f"H1 (oasdiff+Graphify-assisted): measured={_na(h1_run.get('measured'))} "
        f"label={_na(h1_run.get('label'))} "
        f"sample_size={_na(h1_run.get('sample_size'))}. "
        f"H2 (oasdiff+Graphify-primary): measured={_na(h2_run.get('measured'))} "
        f"label={_na(h2_run.get('label'))} "
        f"sample_size={_na(h2_run.get('sample_size'))}. "
        "ShopNova has 0 same-contract OpenAPI revision pairs; D/E/H use "
        "runtime_not_dataset pets fixture only. Fixture results stay separate "
        "from dataset benchmarks. Acceptance P/R/F1 stay null."
    )
    dashboard["config_rerun_status"] = _t61u_config_rerun_status(runs)
    markdown = {
        "architecture_tradeoffs.md": (
            "# Architecture trade-offs\n\n"
            "Phase 2 decision: **INCONCLUSIVE**. No RETAIN/REPLACE/GO claims.\n\n"
            f"- {CONFIG_DISPLAY_NAMES['A']} completed a 30-case exploratory "
            "AskKnowledge run on the 589-document ShopNova corpus; acceptance "
            "P/R/F1 stay null.\n"
            f"- {CONFIG_DISPLAY_NAMES['B']} exploratory Graphify CLI plus RAG "
            f"is measured on sample_size={_na(b_run.get('sample_size'))}; "
            "product adapter is #731.\n"
            f"- {CONFIG_DISPLAY_NAMES['C']} exploratory Graphify-primary "
            f"AskKnowledge is measured on sample_size={_na(c_run.get('sample_size'))}; "
            "acceptance remains INCONCLUSIVE.\n"
            f"- {CONFIG_DISPLAY_NAMES['D']} and {CONFIG_DISPLAY_NAMES['E']}: "
            "evaluation harness is wired; dataset revision pairs remain gated. "
            "Historical Config E/H1/H2 runs did not provide oasdiff findings to the model.\n"
            f"- {CONFIG_DISPLAY_NAMES['H1']} and {CONFIG_DISPLAY_NAMES['H2']} "
            "remain evaluation-only until combined value is demonstrated.\n"
            f"- {CONFIG_DISPLAY_NAMES['G']} stub stays fail-closed.\n"
        ),
        "competitive_advantage_report.md": (
            "# Competitive advantage report\n\n"
            "Hands-on competitor evaluation is **INCONCLUSIVE**.\n"
            "Documented claims stay separate from measured results.\n"
            "External competitor solutions remain the full F1–F14 registry: "
            + ", ".join(COMPETITOR_PRODUCT_NAMES[f"F{i}"] for i in range(1, 15))
            + ". Issue text currently names F1–F10.\n"
            f"Feature matrix verification_date remains {feature.get('verification_date')}.\n"
            "measured_benchmark_results remains not_executed for competitive "
            "accuracy. F6 and F13 are limited measured runtime probes only.\n\n"
            "## Measured Kernector exploratory results\n\n"
            f"- {CONFIG_DISPLAY_NAMES['A']} executed "
            f"{_na(a_run.get('sample_size'))} ShopNova cases: "
            f"claim citations {_na(a_run.get('claim_citation_valid'))}/"
            f"{_na(a_run.get('claim_citation_total'))}, "
            f"tokens {_na(a_run.get('total_tokens'))}, cost null.\n"
            f"- {CONFIG_DISPLAY_NAMES['B']} executed "
            f"{_na(b_run.get('sample_size'))} ShopNova cases with mean Graphify "
            f"hits {_na(b_run.get('mean_graphify_hits'))}.\n"
            f"- {CONFIG_DISPLAY_NAMES['C']} executed "
            f"{_na(c_run.get('sample_size'))} ShopNova Graphify-primary cases. "
            "Private corpus Graphify-primary coverage stays in local "
            "reports.\n"
            f"- {CONFIG_DISPLAY_NAMES['D']} and {CONFIG_DISPLAY_NAMES['E']} "
            "ran runtime probes only; dataset revision pairs were unavailable.\n"
            f"- {CONFIG_DISPLAY_NAMES['H1']} and {CONFIG_DISPLAY_NAMES['H2']} "
            f"runtime sample sizes {_na(h1_run.get('sample_size'))} / "
            f"{_na(h2_run.get('sample_size'))}.\n"
            f"- {CONFIG_DISPLAY_NAMES['G']} and {CONFIG_DISPLAY_NAMES['G+oasdiff']} "
            "were not executed. Claude Code CLI is missing and the live adapter "
            "is fail-closed.\n\n"
            "## Where Kernector currently stands versus competitors\n\n"
            "Hands-on F1–F14 comparison is unauthorized. Documentation evidence "
            "cannot be treated as measured superiority. Remaining gaps: frozen "
            "dual-reviewed ground truth, same-contract revision pairs, live "
            "external toolchain session, and authorized competitor tenants.\n"
            "Commercial assumptions that still need customer validation: "
            "willingness to pay, SaaS versus consulting packaging, and whether "
            "Graphify-assisted coverage is valued over RAG-only answers.\n"
        ),
        "architecture_recommendations.md": (
            "# Architecture recommendations\n\n"
            "Overall: **INCONCLUSIVE**. Historical markers: Graphify **IMPROVE**, "
            "oasdiff **REASSESS**. Current t61u decisions: Graphify **DEFER**, "
            "oasdiff **IMPROVE**. t76u native-workflow investigation completed; "
            "Graphify remains **DEFER**. Acceptance evidence is insufficient "
            "for production integration.\n\n"
            "## Measured exploratory evidence (not acceptance-grade)\n\n"
            f"- {CONFIG_DISPLAY_NAMES['A']}: 30-case ShopNova AskKnowledge on "
            f"the 589-document corpus. Latency p50 {_na(a_run.get('latency_p50_ms'))} ms, "
            f"p95 {_na(a_run.get('latency_p95_ms'))} ms. "
            f"Claim citation validity {_na(a_run.get('claim_citation_valid'))}/"
            f"{_na(a_run.get('claim_citation_total'))} "
            f"({_na(a_run.get('citation_accuracy'))}). "
            "Original overlay claim validity was 9/140 before identifier mapping "
            "replay. Precision/Recall/F1 remain null.\n"
            f"- {CONFIG_DISPLAY_NAMES['C']}: Graphify-primary exploratory "
            f"impacts={_na(_impact_total(c_run))}, claim citations "
            f"{_na(c_run.get('claim_citation_valid'))}/"
            f"{_na(c_run.get('claim_citation_total'))}, "
            f"mean Graphify hits {_na(c_run.get('mean_graphify_hits'))}, "
            f"latency p50 {_na(c_run.get('latency_p50_ms'))} ms. "
            f"rag_fallback_used_cases={_na(c_run.get('rag_fallback_used_cases'))}. "
            "This is not impact ground truth.\n"
            f"- {CONFIG_DISPLAY_NAMES['B']}: Graphify-assisted RAG exploratory "
            f"impacts={_na(_impact_total(b_run))}, claim citations "
            f"{_na(b_run.get('claim_citation_valid'))}/"
            f"{_na(b_run.get('claim_citation_total'))}, "
            f"mean Graphify hits {_na(b_run.get('mean_graphify_hits'))}, "
            f"query truncated cases {_na(b_run.get('query_truncated_cases'))}. "
            "Product fusion remains unimplemented (#731).\n"
            f"- {CONFIG_DISPLAY_NAMES['D']}: pinned oasdiff runtime found "
            f"{_na(d_run.get('finding_count'))} changes on a synthetic pets "
            "revision pair. ShopNova applicable revision pairs: 0.\n"
            f"- {CONFIG_DISPLAY_NAMES['E']}: historical runtime hybrid "
            f"successful_cases={_na(e_run.get('successful_cases'))}. "
            "The historical run did not provide oasdiff findings to the model. "
            "Confirmed findings fail closed without valid citations.\n"
            f"- {CONFIG_DISPLAY_NAMES['H1']}: historical runtime hybrid "
            f"successful_cases={_na(h1_run.get('successful_cases'))}, "
            f"label={_na(h1_run.get('label'))}. "
            "The historical run did not provide oasdiff findings to the model.\n"
            f"- {CONFIG_DISPLAY_NAMES['H2']}: historical runtime hybrid "
            f"successful_cases={_na(h2_run.get('successful_cases'))}, "
            f"label={_na(h2_run.get('label'))}. "
            "The historical run did not provide oasdiff findings to the model.\n\n"
            "## Decision answers from current evidence\n\n"
            "- Does Graphify improve Kernector? Compare A vs B exploratory "
            f"impacts {_na(_impact_total(a_run))} vs {_na(_impact_total(b_run))} "
            f"and claim citations {_na(a_run.get('claim_citation_valid'))}/"
            f"{_na(a_run.get('claim_citation_total'))} vs "
            f"{_na(b_run.get('claim_citation_valid'))}/"
            f"{_na(b_run.get('claim_citation_total'))}. Acceptance P/R/F1 are "
            "unavailable, so Graphify stays DEFER rather than ADOPT.\n"
            "- Can Graphify replace RAG? Exploratory C does not provide "
            "acceptance evidence that Graphify-primary retrieval can replace RAG. "
            f"Config C rag_fallback_used_cases="
            f"{_na(c_run.get('rag_fallback_used_cases'))}.\n"
            "- Does oasdiff justify integration? CLI oasdiff detects contract "
            "diffs when a valid revision pair exists. Product ingest and mapped "
            "classification remain insufficient for production integration. "
            "oasdiff decision: IMPROVE for evaluation mapping; production ADR "
            "0021 mapper stays unchanged.\n"
            "- Can external tools reproduce Kernector? Config G remains "
            "fail-closed. Hands-on competitor probes: F6 Bump.sh and F13 "
            "SonarQube MEASURED; F1/F3/F4/F5/F8/F11/F12 BLOCKED_NO_ACCESS; "
            "F2/F7/F9 FAILED_EXECUTION; F10 NOT_APPLICABLE. Impact scores "
            "stay INCONCLUSIVE.\n"
            "- Minimum effective architecture: retain existing RAG (Config A). "
            "Do not combine Graphify and oasdiff in production from current "
            "diagnostic evidence.\n"
            "- Capabilities: retain RAG baseline; improve citation validation; "
            "keep oasdiff for contract diffs; defer production Graphify to #731; "
            "defer H1/H2 to evaluation-only; defer Config G until a live MCP "
            "session exists.\n"
            "- SaaS versus Open Source + Consulting: technical split remains "
            "INCONCLUSIVE and still requires customer validation.\n"
        ),
        "roadmap_recommendations.md": (
            "# Roadmap recommendations\n\n"
            "- #734 evaluation harness continuation\n"
            "- #608 Graphify evaluation remains INCONCLUSIVE\n"
            "- #731 production Graphify adapter\n"
            "- #725 / #343 willingness-to-pay deferred\n"
            "- Do not change existing backlog priorities in this Phase 2 report.\n"
        ),
        "executive_summary.md": (
            "# Executive summary — #733 Phase 2\n\n"
            "Overall decision: **INCONCLUSIVE**.\n\n"
            "Phase 1 history is preserved. Issue #733 stays open.\n"
            "Acceptance-grade execution of "
            + ", ".join(CONFIG_DISPLAY_NAMES[cid] for cid in CONFIG_ROWS)
            + " did not run: eligible_core=0, corpus hash drift, no dual "
            "reviewers, no frozen GT.\n"
            f"Graphify incremental value: A impacts {_na(_impact_total(a_run))}, "
            f"B impacts {_na(_impact_total(b_run))} mean hits "
            f"{_na(b_run.get('mean_graphify_hits'))}, C impacts "
            f"{_na(_impact_total(c_run))} mean hits "
            f"{_na(c_run.get('mean_graphify_hits'))}; acceptance P/R/F1 stay null.\n"
            "oasdiff incremental value: runtime fixture and identical-pair "
            "probes are recorded; dataset scoring needs revision pairs.\n"
            f"Config E runtime hybrid successful_cases="
            f"{_na(e_run.get('successful_cases'))} after citation recovery; "
            "confirmed findings still fail closed without valid citations. "
            "H2 successful_cases counts runtime completion, including "
            "Graphify-primary abstention with 0 impacts.\n"
            f"Exploratory Config A AskKnowledge is measured for latency "
            f"(p50 {_na(a_run.get('latency_p50_ms'))} ms) and citation accuracy "
            f"({_na(a_run.get('claim_citation_valid'))}/"
            f"{_na(a_run.get('claim_citation_total'))}); original overlay was "
            "9/140; acceptance Precision/Recall/F1 stay null.\n"
            "Historical #734 Config A 30-case citation accuracy was "
            "0.04807692307692308; original Phase 2 overlay was "
            "0.06428571428571428.\n"
            "Private exploratory coverage numbers stay local.\n"
            "Decision questions remain INCONCLUSIVE until frozen dual-reviewed "
            "ground truth exists.\n"
            "t61u Graphify decision: DEFER. t61u oasdiff decision: IMPROVE.\n"
            "t76u Graphify native-workflow investigation completed. "
            "Graphify remains DEFER. Acceptance remains INCONCLUSIVE.\n"
            + _t61u_previous_versus_current()
            + "\n"
        ),
    }
    variant_comparison = dashboard.get("graphify_variant_comparison") or _t61u_variant_comparison()
    t61u_summary = _rca_json("t61u_summary.json")
    t76u_summary = _t76u_summary()
    t81u_summary = _t81u_summary()
    report_summary = dict(t61u_summary)
    if t76u_summary.get("generated_at"):
        report_summary["generated_at"] = t76u_summary.get("generated_at")
        report_summary["run_label"] = t76u_summary.get("run_label") or "t76u"
    if t81u_summary.get("generated_at"):
        report_summary["generated_at"] = t81u_summary.get("generated_at")
        report_summary["run_label"] = t81u_summary.get("run_label") or "t81u"
    t103u_summary = _t103u_summary()
    if t103u_summary.get("generated_at"):
        report_summary["generated_at"] = t103u_summary.get("generated_at")
        report_summary["run_label"] = t103u_summary.get("run_label") or "t103u"
    t137u_summary = _t137u_summary()
    if t137u_summary.get("generated_at"):
        report_summary["generated_at"] = t137u_summary.get("generated_at")
        report_summary["run_label"] = t137u_summary.get("run_label") or "t137u"
    t143u_summary = _t143u_summary()
    if t143u_summary.get("generated_at"):
        report_summary["generated_at"] = t143u_summary.get("generated_at")
        report_summary["run_label"] = t143u_summary.get("run_label") or "t143u"
    t153u_summary = _t153u_summary()
    if t153u_summary.get("generated_at"):
        report_summary["generated_at"] = t153u_summary.get("generated_at")
        report_summary["run_label"] = t153u_summary.get("run_label") or "t153u"
    enrich_dashboard(
        dashboard,
        commit_sha=commit,
        runs=runs["exploratory"],
        feature=feature,
        shopnova=shopnova,
        private_corpus=private,
        public_manifest=_optional_json(PUBLIC_OPENAPI_MANIFEST),
        public_manifest_hash=file_sha256(PUBLIC_OPENAPI_MANIFEST),
        gt=_rca_json("t81u_ground_truth_status.json")
        or _rca_json("t61u_ground_truth_status.json"),
        summary=report_summary,
        variants=_rca_json("t61u_oasdiff_variants.json"),
        resources=_rca_json("t61u_graphify_resources.json"),
        diagnosis=diagnosis,
        cli=cli,
        controlled=controlled,
        split=_rca_json("t61u_split.json"),
        variant_rows=list(variant_comparison.get("rows") or []),
        customer=_optional_json(COMP / "customer_matrix.json"),
        pricing=_optional_json(COMP / "pricing_matrix.json"),
        distribution=_optional_json(COMP / "distribution_matrix.json"),
        adoption=_optional_json(COMP / "adoption_matrix.json"),
        history_dir=(
            OUT / "history" / "previous_runs"
            if (OUT / "history" / "previous_runs").is_dir()
            else CANONICAL_OUT / "history" / "previous_runs"
        ),
    )
    t76u_rows = _t76u_experiment_rows()
    if t76u_rows and dashboard.get("graphify_native_investigation"):
        dashboard["graphify_experiments"] = list(
            dashboard.get("graphify_experiments") or []
        ) + t76u_rows
    return {
        "benchmark_manifest.json": manifest,
        "configuration_comparison.json": comparison,
        "benchmark_execution_results.json": execution,
        "statistical_analysis.json": stats,
        "failure_analysis.json": failures,
        "acceptance_traceability.json": trace,
        "unblock_register.json": unblock,
        "continuation_contract.json": continuation,
        "current_results_manifest.json": current_results_manifest(dashboard),
        "comparative_dashboard.html": render_html(dashboard),
        "README.md": _readme_text(),
        **markdown,
    }


ALLOWED_ROOT_FILES = frozenset(
    {"README.md", "comparative_dashboard.html", "native_agent_comparative_dashboard.html"}
)
OBSOLETE_ROOT_FILES = (
    "executive_summary.md",
    "architecture_recommendations.md",
    "architecture_tradeoffs.md",
    "competitive_advantage_report.md",
    "roadmap_recommendations.md",
    "benchmark_manifest.json",
    "benchmark_execution_results.json",
    "configuration_comparison.json",
    "statistical_analysis.json",
    "failure_analysis.json",
    "acceptance_traceability.json",
    "continuation_contract.json",
    "unblock_register.json",
    "shopnova_benchmark_dashboard.html",
)
OBSOLETE_FLAT_RCA_FILES = (
    "config_c_isolation.json",
    "graphify_direct_queries.json",
    "graphify_freshness.json",
    "graphify_index_inventory.json",
    "graphify_standalone_after_recovery_score.json",
    "graphify_standalone_after_score.json",
    "graphify_standalone_before_score.json",
    "graphify_standalone_capability_score.json",
    "graphify_standalone_current_format_score.json",
    "hybrid_shared_capabilities.json",
    "oasdiff_cli_standalone.json",
    "oasdiff_engine_levels.json",
    "oasdiff_normalizer_public_specs.json",
    "oasdiff_standalone_public.json",
    "openapi_public_independent_review.json",
)


def _remove_obsolete_outputs() -> None:
    """Delete superseded #733 paths so the canonical tree cannot be recreated.

    Historical snapshots under history/previous_runs/ stay unchanged.
    """
    for filename in OBSOLETE_ROOT_FILES:
        path = OUT / filename
        if path.is_file():
            path.unlink()
    for filename in OBSOLETE_FLAT_RCA_FILES:
        path = OUT / "rca" / filename
        if path.is_file():
            path.unlink()
    unexpected = [
        path.name
        for path in sorted(OUT.iterdir())
        if path.is_file() and path.name not in ALLOWED_ROOT_FILES
    ]
    if unexpected:
        raise ReportGenerationError(
            "733 root contains unexpected files: " + ", ".join(unexpected)
        )


def _register_history(dashboard: dict[str, Any]) -> None:
    """Persist the current run snapshot without overwriting prior snapshots.

    Args:
        dashboard (dict[str, Any]): Enriched dashboard payload.

    Raises:
        ReportGenerationError: If the current run identifier is missing.
    """
    header = dashboard.get("header") or {}
    run_id = str(header.get("run_id") or "").strip()
    if not run_id:
        raise ReportGenerationError("current run_id missing; report generation failed")
    previous = OUT / "history" / "previous_runs"
    previous.mkdir(parents=True, exist_ok=True)
    snapshot_dir = previous / run_id
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    _write_json(snapshot_dir / "summary.json", history_snapshot(dashboard))
    entries = []
    for child in sorted(previous.iterdir()):
        if child.is_dir():
            entries.append(
                {
                    "run_id": child.name,
                    "path": f"history/previous_runs/{child.name}",
                }
            )
    _write_json(
        previous / "index.json",
        {
            "current_run_id": run_id,
            "runs": entries,
            "note": (
                "Historical snapshots are preserved. Current metrics are not "
                "substituted with historical scores."
            ),
        },
    )


def _canonical_twelve_tab_html() -> str | None:
    """Return the committed 12-tab dashboard when it is the canonical report."""
    path = CANONICAL_OUT / "comparative_dashboard.html"
    if not path.is_file():
        return None
    html = path.read_text(encoding="utf-8")
    if 'id="exec"' in html and "const DATA = " not in html:
        return html if html.endswith("\n") else html + "\n"
    return None


def generate() -> None:
    """Write all #733 consolidated artifacts after privacy and pin checks."""
    before_734 = {path: path.read_bytes() for path in PROTECTED_734}
    artifacts = build_artifacts()
    twelve_tab = _canonical_twelve_tab_html()
    if twelve_tab is not None:
        artifacts["comparative_dashboard.html"] = twelve_tab
    OUT.mkdir(parents=True, exist_ok=True)
    for name, payload in artifacts.items():
        target = _artifact_path(name)
        if isinstance(payload, str):
            _write_text(target, payload)
        else:
            _write_json(target, payload)
    if OUT == CANONICAL_OUT:
        _remove_obsolete_outputs()
    after_734 = {path: path.read_bytes() for path in PROTECTED_734}
    if before_734 != after_734:
        raise ReportGenerationError("generator modified protected #734 deliverables")
    dashboard_html = artifacts["comparative_dashboard.html"]
    current_path = OUT / "results" / "current_results_manifest.json"
    if not current_path.is_file():
        raise ReportGenerationError("current_results_manifest.json was not written")
    if twelve_tab is not None:
        return
    match_start = dashboard_html.find("const DATA = ")
    match_end = dashboard_html.find(";\n", match_start)
    if match_start == -1 or match_end == -1:
        raise ReportGenerationError("dashboard HTML is missing embedded DATA")
    raw = dashboard_html[match_start + len("const DATA = ") : match_end]
    dashboard = json.loads(raw.replace("<\\/", "</"))
    _register_history(dashboard)
    try:
        validate_report_consistency(
            html=dashboard_html,
            dashboard=dashboard,
            current_manifest=json.loads(current_path.read_text(encoding="utf-8")),
            a_run=_exploratory_run(_load_run_artifacts(), "A"),
        )
    except ValueError as exc:
        raise ReportGenerationError(str(exc)) from exc
    if OUT == CANONICAL_OUT:
        _write_local_confidential_dashboards(dashboard)


def main() -> int:
    """CLI entry point.

    Returns:
        int: 0 on success, 1 on fail-closed errors.
    """
    parser = argparse.ArgumentParser(description="Generate #733 report artifacts")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Write generated artifacts to this directory instead of the canonical deliverable path",
    )
    args = parser.parse_args()
    if args.out is not None:
        configure_out(args.out)
    try:
        generate()
    except ReportGenerationError as exc:
        print(f"generate_733_report failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
