"""Permanent #733 12-tab dashboard payload, history, and consistency checks.

Builders consume validated execution artifacts. Missing measurements stay
``None`` and render as N/A. Diagnostic scores are never promoted to
acceptance-grade evidence.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
SPIKE = SCRIPTS.parent
REPO = Path(__file__).resolve().parents[5]
if str(SPIKE) not in sys.path:
    sys.path.insert(0, str(SPIKE))

from contracts.competitor_matrix import COMPETITOR_CAPABILITY_KEYS  # noqa: E402

TABS: tuple[str, ...] = (
    "exec",
    "objectives",
    "datasets",
    "configs",
    "graphify",
    "oasdiff",
    "competitors",
    "objvs",
    "diff",
    "arch",
    "roadmap",
    "accept",
)
TAB_LABELS: dict[str, str] = {
    "exec": "1. Executive Summary",
    "objectives": "2. Kernector Product Objectives",
    "datasets": "3. Dataset Coverage",
    "configs": "4. Architecture Configurations",
    "graphify": "5. Graphify Evaluation",
    "oasdiff": "6. oasdiff Evaluation",
    "competitors": "7. Competitor Matrix",
    "objvs": "8. Business Objectives vs Competitors",
    "diff": "9. Competitive Differentiation",
    "arch": "10. Architecture Decisions",
    "roadmap": "11. Roadmap Recommendations",
    "accept": "12. Evidence and Acceptance Status",
}
SHORT_CONFIG_NAMES: dict[str, str] = {
    "A": "Kernector RAG",
    "B": "RAG + Graphify",
    "C": "Graphify-primary retrieval",
    "D": "Standalone oasdiff",
    "E": "RAG + oasdiff",
    "F": "Competitor baselines",
    "G": "External toolchain",
    "G+oasdiff": "External toolchain + oasdiff",
    "H1": "RAG + Graphify + oasdiff",
    "H2": "Graphify-primary + oasdiff",
}
COMPARISON_PAIRS: tuple[tuple[str, str], ...] = (
    ("A", "B"),
    ("A", "C"),
    ("B", "C"),
    ("A", "E"),
    ("D", "E"),
    ("B", "H1"),
    ("E", "H1"),
    ("C", "H2"),
    ("H1", "H2"),
    ("H1", "G+oasdiff"),
)
DATASET_IDS: tuple[str, ...] = (
    "shopnova",
    "private_corpus",
    "real_private_apis",
    "public_openapi",
    "graphify_dependency",
)
GRAPHIFY_EXPERIMENTS: tuple[tuple[str, str], ...] = (
    ("G1", "Standalone Graphify"),
    ("G2", "Repository-scoped retrieval"),
    ("G3", "Project-first retrieval and selective dependency expansion"),
    ("G4", "Framework registration recovery"),
    ("G5", "Graphify-assisted RAG candidate (G3 + G4)"),
    ("G6", "Deterministic dependency extraction"),
    ("B", "Graphify-assisted RAG"),
    ("C", "Graphify-primary retrieval"),
)
CANONICAL_DASHBOARD = (
    "data/eval/spikes/734/deliverables/733/comparative_dashboard.html"
)
DECISION_KEYS: tuple[str, ...] = (
    "existing_rag",
    "graphify",
    "oasdiff",
    "combined",
    "deterministic",
    "external_toolchain",
)
ALLOWED_DECISIONS: frozenset[str] = frozenset(
    {
        "ADOPT",
        "RETAIN",
        "IMPROVE",
        "INTEGRATE",
        "REPLACE",
        "DEFER",
        "REJECT",
        "REASSESS",
        "INCONCLUSIVE",
    }
)


def compact_run_id(
    generated_at: str | None,
    commit_sha: str,
    label: str = "t61u",
) -> str:
    """Return a deterministic run identifier from artifact timestamps.

    Args:
        generated_at (str | None): ISO timestamp from the latest execution summary.
        commit_sha (str): Git commit SHA pinned by the report generator.
        label (str): Investigation label such as ``t61u`` or ``t76u``.

    Returns:
        str: Compact run identifier such as ``733-t61u-20261223T125035Z``.
    """
    raw = (generated_at or "").strip()
    safe_label = "".join(ch for ch in (label or "t61u") if ch.isalnum()) or "t61u"
    if raw:
        stamp = (
            raw.replace("-", "")
            .replace(":", "")
            .replace(".", "")
            .replace("+00:00", "Z")
        )
        if "T" in stamp:
            date, rest = stamp.split("T", 1)
            rest = rest.split("Z", 1)[0][:6]
            return f"733-{safe_label}-{date}T{rest}Z"
    return f"733-report-{commit_sha[:12]}"


def file_sha256(path: Path) -> str | None:
    """Return a file SHA-256 digest, or ``None`` when the file is missing."""
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _metric(value: Any) -> Any:
    """Keep missing measurements as ``None`` rather than substituting zero."""
    if value is None or value == "":
        return None
    return value


def _prefer(primary: Any, fallback: Any) -> Any:
    """Return the primary metric unless it is missing.

    Args:
        primary (Any): Preferred held-out or current measurement.
        fallback (Any): Fallback measurement when the primary is absent.

    Returns:
        Any: The selected metric, keeping ``None`` when both are missing.
    """
    if primary is not None and primary != "":
        return _metric(primary)
    return _metric(fallback)


def _cite_validity(run: dict[str, Any]) -> float | None:
    valid = run.get("claim_citation_valid")
    total = run.get("claim_citation_total")
    if valid is None or total in (None, 0):
        return None
    return float(valid) / float(total)


def _executed_scenarios(runs: dict[str, dict[str, Any]]) -> int:
    total = 0
    for payload in runs.values():
        sample = payload.get("sample_size")
        if isinstance(sample, int) and sample > 0 and payload.get("measured") is True:
            total += sample
    return total


def build_header(
    *,
    commit_sha: str,
    summary: dict[str, Any],
    runs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Build the dashboard header from the latest completed execution.

    Args:
        commit_sha (str): Current repository commit SHA.
        summary (dict[str, Any]): Latest investigation summary artifact.
        runs (dict[str, dict[str, Any]]): Exploratory run payloads.

    Returns:
        dict[str, Any]: Header fields for the canonical dashboard.
    """
    timestamp = summary.get("generated_at") or runs.get("A", {}).get("generated_at")
    run_id = compact_run_id(
        timestamp if isinstance(timestamp, str) else None,
        commit_sha,
        label=str(summary.get("run_label") or "t61u"),
    )
    return {
        "brand": "Kernector",
        "subtitle": "Architecture & Competitive Intelligence",
        "issue": 733,
        "run_id": run_id,
        "timestamp": timestamp,
        "commit_sha": commit_sha,
        "overall_status": "INCONCLUSIVE",
        "dataset_default": "all",
        "run_default": run_id,
    }


def build_kpis(
    *,
    comparison: dict[str, Any],
    runs: dict[str, dict[str, Any]],
    eligible_core: int,
) -> dict[str, Any]:
    """Build overview KPI cards from current artifacts.

    Args:
        comparison (dict[str, Any]): Configuration comparison payload.
        runs (dict[str, dict[str, Any]]): Exploratory run payloads.
        eligible_core (int): Acceptance-eligible case count.

    Returns:
        dict[str, Any]: KPI values with missing metrics left as ``None``.
    """
    configs = comparison.get("configurations") or {}
    best_cite = None
    best_cite_label = None
    for config_id in ("A", "B", "C", "E", "H1", "H2"):
        run = runs.get(config_id) or {}
        validity = _cite_validity(run)
        if validity is None:
            continue
        if best_cite is None or validity > best_cite:
            best_cite = validity
            best_cite_label = (
                f"{run.get('claim_citation_valid')}/{run.get('claim_citation_total')}"
            )
    return {
        "configuration_count": len(configs),
        "competitor_count": 13,
        "executed_scenarios": _executed_scenarios(runs) or None,
        "acceptance_eligible_cases": int(eligible_core),
        "best_citation_validity": best_cite,
        "best_citation_validity_label": best_cite_label,
        "best_impact_detection_f1": None,
        "citation_versus_impact_note": (
            "Citation validity is not impact-detection accuracy."
        ),
    }


def build_incremental_comparisons(
    comparison: dict[str, Any],
) -> list[dict[str, Any]]:
    """Compare equivalent configuration pairs using applicable shared fields.

    Args:
        comparison (dict[str, Any]): Configuration comparison payload.

    Returns:
        list[dict[str, Any]]: Incremental comparison rows.
    """
    configs = comparison.get("configurations") or {}
    rows: list[dict[str, Any]] = []
    for left, right in COMPARISON_PAIRS:
        left_row = configs.get(left) or {}
        right_row = configs.get(right) or {}
        rows.append(
            {
                "pair": f"{left} vs {right}",
                "left": left,
                "right": right,
                "left_name": left_row.get("display_name"),
                "right_name": right_row.get("display_name"),
                "left_status": left_row.get("status"),
                "right_status": right_row.get("status"),
                "precision_left": _metric(left_row.get("precision")),
                "precision_right": _metric(right_row.get("precision")),
                "recall_left": _metric(left_row.get("recall")),
                "recall_right": _metric(right_row.get("recall")),
                "f1_left": _metric(left_row.get("f1")),
                "f1_right": _metric(right_row.get("f1")),
                "citation_left": _metric(left_row.get("citation_accuracy")),
                "citation_right": _metric(right_row.get("citation_accuracy")),
                "latency_left": _metric(left_row.get("latency_p50_ms")),
                "latency_right": _metric(right_row.get("latency_p50_ms")),
                "sample_left": _metric(left_row.get("sample_size")),
                "sample_right": _metric(right_row.get("sample_size")),
                "applicable_note": (
                    "Only equivalent applicable scenarios are compared. "
                    "Acceptance P/R/F1 stay N/A without frozen ground truth."
                ),
            }
        )
    return rows


def build_graphify_experiments(
    *,
    variant_rows: list[dict[str, Any]],
    runs: dict[str, dict[str, Any]],
    resources: dict[str, Any],
) -> list[dict[str, Any]]:
    """Map registered Graphify experiments onto current artifacts.

    Args:
        variant_rows (list[dict[str, Any]]): G1–G6 comparison rows.
        runs (dict[str, dict[str, Any]]): Exploratory run payloads.
        resources (dict[str, Any]): Graphify resource measurements.

    Returns:
        list[dict[str, Any]]: Experiment cards for the Graphify tab.
    """
    by_variant = {str(row.get("variant")): row for row in variant_rows}
    experiments: list[dict[str, Any]] = []
    for ident, title in GRAPHIFY_EXPERIMENTS:
        if ident in {"B", "C"}:
            run = runs.get(ident) or {}
            experiments.append(
                {
                    "id": ident,
                    "title": title,
                    "dataset": "shopnova",
                    "precision": None,
                    "recall": None,
                    "f1": None,
                    "latency_p50_ms": _metric(run.get("latency_p50_ms")),
                    "mean_hit_count": _metric(run.get("mean_graphify_hits")),
                    "query_truncated_cases": _metric(run.get("query_truncated_cases")),
                    "sample_size": _metric(run.get("sample_size")),
                    "status": run.get("status") or "not_executed",
                    "acceptance_grade": False,
                }
            )
            continue
        row = by_variant.get(ident) or {}
        resource = resources.get(ident) or {}
        experiments.append(
            {
                "id": ident,
                "title": title,
                "dataset": "graphify_dependency",
                "precision": _prefer(
                    row.get("held_out_retrieval_precision"),
                    row.get("retrieval_precision"),
                ),
                "recall": _prefer(
                    row.get("held_out_retrieval_recall"),
                    row.get("retrieval_recall"),
                ),
                "f1": _prefer(row.get("held_out_retrieval_f1"), row.get("retrieval_f1")),
                "selected_f1": _prefer(
                    row.get("held_out_selected_f1"),
                    row.get("selected_f1"),
                ),
                "false_positive": _prefer(
                    row.get("held_out_retrieval_fp"),
                    row.get("retrieval_fp"),
                ),
                "false_negative": _prefer(
                    row.get("held_out_retrieval_fn"),
                    row.get("retrieval_fn"),
                ),
                "mean_elapsed_ms": _prefer(
                    row.get("held_out_retrieval_mean_elapsed_ms"),
                    row.get("mean_elapsed_ms"),
                ),
                "mean_hit_count": _prefer(
                    row.get("held_out_retrieval_mean_hit_count"),
                    row.get("mean_hit_count"),
                ),
                "cpu_seconds": _prefer(resource.get("cpu_seconds"), row.get("cpu_seconds")),
                "max_rss_mb": _prefer(resource.get("max_rss_mb"), row.get("max_rss_mb")),
                "wall_ms": _prefer(resource.get("wall_ms"), row.get("wall_ms")),
                "indexing_elapsed_ms": _prefer(
                    resource.get("indexing_elapsed_ms"),
                    row.get("indexing_elapsed_ms"),
                ),
                "acceptance_grade": False,
                "diagnostic": ident == "G2",
            }
        )
    return experiments


def _sanitize_oasdiff_row(row: dict[str, Any], variant: str) -> dict[str, Any]:
    classification = (
        row.get("o3_classification")
        or row.get("classification")
        or ("breaking" if row.get("predicted_breaking") is True else None)
        or ("non_breaking" if row.get("predicted_breaking") is False else None)
    )
    expected_breaking = row.get("expected_breaking")
    expected_class = None
    if expected_breaking is True:
        expected_class = "breaking"
    elif expected_breaking is False:
        expected_class = "non_breaking"
    predicted = row.get("predicted_breaking")
    passed = None
    if expected_breaking is not None and predicted is not None:
        passed = bool(expected_breaking) == bool(predicted)
    return {
        "variant": variant,
        "scenario_id": row.get("scenario_id") or row.get("pair_id"),
        "dataset": (
            "public_openapi"
            if str(row.get("pair_id") or "").startswith("openai")
            or str(row.get("scenario_id") or "").startswith("openai")
            else "real_private_apis"
        ),
        "expected_change": row.get("change_ids"),
        "actual_detected_change": row.get("change_ids") if row.get("ok") is True else None,
        "raw_oasdiff_classification": row.get("engine_severities") or row.get("raw_detection"),
        "kernector_classification": classification,
        "expected_compatibility_classification": expected_class,
        "pass_fail": (
            "pass" if passed is True else "fail" if passed is False else "N/A"
        ),
        "historical_o2_classification": row.get("historical_o2_classification"),
        "ok": row.get("ok"),
        "elapsed_ms": _metric(row.get("elapsed_ms")),
    }


def build_oasdiff_scenarios(variants: dict[str, Any]) -> list[dict[str, Any]]:
    """Return sanitized oasdiff scenario rows without specification bodies.

    Args:
        variants (dict[str, Any]): t61u oasdiff variant artifact.

    Returns:
        list[dict[str, Any]]: Scenario detail rows.
    """
    rows: list[dict[str, Any]] = []
    for variant in ("O1", "O2", "O3", "O4", "O5"):
        block = variants.get(variant) or {}
        for key in ("controlled", "public_pairs", "pairs"):
            for item in block.get(key) or []:
                if isinstance(item, dict):
                    rows.append(_sanitize_oasdiff_row(item, variant))
    return rows


def build_oasdiff_pipeline(
    *,
    diagnosis: dict[str, Any],
    cli: dict[str, Any],
    variants: dict[str, Any],
    controlled: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return actual status for each oasdiff integration stage.

    Args:
        diagnosis (dict[str, Any]): Public OpenAPI diagnosis artifact.
        cli (dict[str, Any]): Standalone oasdiff CLI artifact.
        variants (dict[str, Any]): t61u oasdiff variants.
        controlled (dict[str, Any]): Controlled real-API summary.

    Returns:
        list[dict[str, Any]]: Pipeline stage statuses.
    """
    o3 = variants.get("O3") or {}
    return [
        {
            "stage": "OpenAPI normalization",
            "status": (
                "partial"
                if diagnosis.get("failed_product_normalizations")
                else "unknown"
            ),
            "failed": _metric(diagnosis.get("failed_product_normalizations")),
            "successful": _metric(diagnosis.get("successful_product_normalizations")),
        },
        {
            "stage": "Revision persistence",
            "status": "runtime_fixture_only",
            "note": "ShopNova has zero same-contract OpenAPI revision pairs.",
        },
        {
            "stage": "oasdiff execution",
            "status": "measured" if cli.get("successful_pairs") is not None else "N/A",
            "successful_pairs": _metric(cli.get("successful_pairs")),
            "pair_count": _metric(cli.get("pair_count")),
        },
        {
            "stage": "Compatibility classification",
            "status": "evaluation_only",
            "o3_controlled_accuracy": _metric(
                (o3.get("controlled_metrics") or {}).get("accuracy")
            ),
            "o3_unknown_rate": _metric(
                (o3.get("controlled_metrics") or {}).get("unknown_rate")
            ),
        },
        {
            "stage": "Downstream impact analysis",
            "status": "INCONCLUSIVE",
            "matched_expected": _metric(controlled.get("matched_expected")),
            "executed": _metric(controlled.get("executed")),
        },
    ]


def _pricing_label(entry: dict[str, Any]) -> str:
    tier = str(entry.get("pricing_evidence_tier") or "").strip()
    if not tier or tier == "unknown":
        return "UNKNOWN"
    return tier


def build_competitor_overview(
    *,
    feature: dict[str, Any],
    customer: dict[str, Any],
    pricing: dict[str, Any],
    distribution: dict[str, Any],
    adoption: dict[str, Any],
) -> list[dict[str, Any]]:
    """Load competitor overview fields from the authoritative registries.

    Args:
        feature (dict[str, Any]): Feature matrix.
        customer (dict[str, Any]): Customer matrix.
        pricing (dict[str, Any]): Pricing matrix.
        distribution (dict[str, Any]): Distribution matrix.
        adoption (dict[str, Any]): Adoption matrix.

    Returns:
        list[dict[str, Any]]: One overview row per competitor.
    """
    customers_by: dict[str, list[str]] = {}
    for item in customer.get("customers") or []:
        cid = str(item.get("competitor") or "")
        if cid:
            customers_by.setdefault(cid, []).append(str(item.get("company") or ""))
    rows: list[dict[str, Any]] = []
    for index in range(1, 14):
        cid = f"F{index}"
        entry = (feature.get("competitors") or {}).get(cid) or {}
        price = (pricing.get("competitors") or {}).get(cid) or {}
        dist = (distribution.get("competitors") or {}).get(cid) or {}
        adopt = (adoption.get("competitors") or {}).get(cid) or {}
        deployment = dist.get("deployment") or adopt.get("deployment") or {}
        rows.append(
            {
                "id": cid,
                "name": entry.get("name"),
                "product_category": entry.get("priority") or "UNKNOWN",
                "target_customers": customers_by.get(cid) or ["UNKNOWN"],
                "deployment_model": deployment.get("status") or "UNKNOWN",
                "deployment_notes": deployment.get("notes"),
                "licensing": price.get("self_hosted_licensing") or "UNKNOWN",
                "pricing_evidence": _pricing_label(price),
                "pricing_notes": price.get("notes"),
                "competition": "documentation_verified",
                "verification_date": feature.get("verification_date")
                or price.get("verification_date"),
                "hands_on_status": "not_executed",
                "measured_benchmark_results": feature.get("measured_benchmark_results"),
                "official_url": entry.get("official_url"),
            }
        )
    return rows


def build_datasets(
    *,
    shopnova: dict[str, Any],
    private_corpus: dict[str, Any],
    public_manifest: dict[str, Any],
    public_manifest_hash: str | None,
    gt: dict[str, Any],
    controlled: dict[str, Any],
    split: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build dataset registry rows from allowlisted metadata only.

    Args:
        shopnova (dict[str, Any]): ShopNova dataset metadata.
        private_corpus (dict[str, Any]): Allowlisted private corpus metadata.
        public_manifest (dict[str, Any]): Public OpenAPI dataset manifest.
        public_manifest_hash (str | None): Hash of the public manifest file.
        gt (dict[str, Any]): Ground-truth status artifact.
        controlled (dict[str, Any]): Real API controlled-change summary.
        split (dict[str, Any]): Graphify temporal split artifact.

    Returns:
        list[dict[str, Any]]: Dataset cards for the Datasets tab.
    """
    held_out = (
        split.get("held_out_case_ids")
        or split.get("held_out")
        or split.get("held_out_ids")
        or []
    )
    tuning = (
        split.get("tuning_case_ids")
        or split.get("tuning")
        or split.get("tuning_ids")
        or []
    )
    graphify_scenarios = None
    if isinstance(held_out, list) or isinstance(tuning, list):
        graphify_scenarios = len(list(held_out) + list(tuning)) or None
    return [
        {
            "id": "shopnova",
            "name": "ShopNova",
            "version": shopnova.get("schema_version") or "v1",
            "dataset_hash": shopnova.get("corpus_sha256"),
            "approved_hash": shopnova.get("approved_corpus_sha256"),
            "source_provenance": "ShopNova migrated evaluation corpus",
            "document_count": shopnova.get("ticket_count"),
            "scenario_count": 30,
            "applicable_configurations": ["A", "B", "C", "E", "H1", "H2"],
            "approved_ground_truth_cases": gt.get("eligible_core", 0),
            "pending_reviews": "owner hash reapproval and dual review",
            "approval_status": shopnova.get("integrity_status"),
            "evidence_cutoff": shopnova.get("corpus_timezone"),
            "limitations": "Corpus hash drift awaiting owner reapproval.",
            "acceptance_eligibility": "INCONCLUSIVE",
            "restricted": False,
        },
        {
            "id": "private_corpus",
            "name": "Private corpus",
            "version": "allowlisted-metadata-only",
            "dataset_hash": private_corpus.get("corpus_sha256"),
            "source_provenance": "Restricted private evaluation corpus",
            "document_count": private_corpus.get("item_count"),
            "scenario_count": None,
            "applicable_configurations": ["A", "B", "C"],
            "approved_ground_truth_cases": 0,
            "pending_reviews": "authorized private inference",
            "approval_status": private_corpus.get("integrity_status"),
            "evidence_cutoff": None,
            "limitations": "Restricted-data notice: private source bodies are omitted.",
            "acceptance_eligibility": "INCONCLUSIVE",
            "restricted": True,
        },
        {
            "id": "real_private_apis",
            "name": "Real private APIs",
            "version": "controlled-changes",
            "dataset_hash": None,
            "source_provenance": "Real APIs with controlled changes; not genuine historical pairs.",
            "document_count": None,
            "scenario_count": controlled.get("scenario_count"),
            "applicable_configurations": ["D", "E", "H1", "H2", "G+oasdiff"],
            "approved_ground_truth_cases": 0,
            "pending_reviews": "controlled labels are independent of engine predictions",
            "approval_status": "diagnostic",
            "evidence_cutoff": None,
            "limitations": (
                "Mode 2 controlled OpenAPI changes are not genuine historical revisions. "
                "Restricted-data notice applies to private specification bodies."
            ),
            "acceptance_eligibility": "not_eligible",
            "restricted": True,
        },
        {
            "id": "public_openapi",
            "name": "Public OpenAPI revisions",
            "version": public_manifest.get("dataset_version") or "v1",
            "dataset_hash": public_manifest_hash,
            "source_provenance": public_manifest.get("producer_repo"),
            "document_count": len(public_manifest.get("pairs") or []) or None,
            "scenario_count": len(public_manifest.get("pairs") or []) or None,
            "applicable_configurations": ["D", "E"],
            "approved_ground_truth_cases": 0,
            "pending_reviews": "dual review unavailable",
            "approval_status": "acceptance_grade=false",
            "evidence_cutoff": None,
            "limitations": "Public historical OpenAPI revision pairs; not dual-reviewed.",
            "acceptance_eligibility": "not_eligible",
            "restricted": False,
        },
        {
            "id": "graphify_dependency",
            "name": "Graphify dependency scenarios",
            "version": "t61u",
            "dataset_hash": gt.get("shopnova_observed_corpus_sha256"),
            "source_provenance": "ShopNova Graphify diagnostic split",
            "document_count": shopnova.get("ticket_count"),
            "scenario_count": graphify_scenarios or 30,
            "applicable_configurations": ["B", "C", "H1", "H2"],
            "approved_ground_truth_cases": gt.get("eligible_core", 0),
            "pending_reviews": gt.get("owner_hash_approval"),
            "approval_status": gt.get("acceptance_status") or "INCONCLUSIVE",
            "evidence_cutoff": gt.get("temporal_split"),
            "limitations": gt.get("labels_source"),
            "acceptance_eligibility": "INCONCLUSIVE",
            "restricted": False,
        },
    ]


def _archived_a_run(directory: Path) -> dict[str, Any]:
    """Load an archived Config A payload when the snapshot contains one.

    Args:
        directory (Path): Historical snapshot directory.

    Returns:
        dict[str, Any]: Archived Config A payload, or an empty dict.
    """
    for candidate in (
        directory / "A.json",
        directory / "runs" / "exploratory" / "A.json",
        directory / "runs" / "A.json",
    ):
        payload = _read_json(candidate)
        if payload:
            return payload
    return {}


def _citation_label(valid: Any, total: Any) -> str | None:
    """Format a citation count pair without using the forbidden current-run prefix.

    Args:
        valid (Any): Valid citation count.
        total (Any): Total citation count.

    Returns:
        str | None: Display label, or ``None`` when either count is missing.
    """
    if valid is None or total in (None, 0, ""):
        return None
    return f"{valid} of {total}"


def _historical_run_entry(directory: Path) -> dict[str, Any]:
    """Build a historical run record from preserved snapshot artifacts.

    Args:
        directory (Path): Historical snapshot directory.

    Returns:
        dict[str, Any]: History row with missing metrics left as ``None``.
    """
    summary_md = directory / "executive_summary.md"
    manifest = _read_json(directory / "benchmark_manifest.json")
    comparison = _read_json(directory / "configuration_comparison.json")
    archived = _archived_a_run(directory)
    configs = list((comparison.get("configurations") or {}).keys())
    a_row = (comparison.get("configurations") or {}).get("A") or {}
    citation_accuracy = _metric(
        archived.get("citation_accuracy")
        if archived.get("citation_accuracy") is not None
        else a_row.get("citation_accuracy")
    )
    dataset_hash = (
        archived.get("dataset_sha256")
        or (manifest.get("shopnova") or {}).get("corpus_sha256")
        or None
    )
    return {
        "run_id": directory.name,
        "timestamp": manifest.get("generated_at")
        or archived.get("generated_at")
        or directory.name,
        "commit_sha": manifest.get("generated_from_commit"),
        "dataset_version": dataset_hash,
        "model_and_prompt_versions": archived.get("chat_model")
        or manifest.get("model_prompt_freeze_status")
        or "unfrozen",
        "validator_version": "historical",
        "changes_introduced": "Preserved historical snapshot",
        "configurations_executed": configs
        or ([archived.get("config")] if archived.get("config") else None),
        "metrics": {
            "precision": _metric(a_row.get("precision") or archived.get("precision")),
            "recall": _metric(a_row.get("recall") or archived.get("recall")),
            "f1": _metric(a_row.get("f1") or archived.get("f1")),
            "citation_accuracy": citation_accuracy,
            "citation_label": _citation_label(
                archived.get("claim_citation_valid"),
                archived.get("claim_citation_total"),
            ),
            "latency_p50_ms": _metric(
                archived.get("latency_p50_ms") or a_row.get("latency_p50_ms")
            ),
            "citation_note": (
                "Historical citation counts stay in archived artifacts and are "
                "not substituted for current-run metrics."
            ),
        },
        "failures": archived.get("status")
        if str(archived.get("status") or "").startswith("blocked")
        else None,
        "remaining_blockers": "Acceptance-grade labels unavailable",
        "historical_reference": True,
        "has_executive_summary": summary_md.is_file(),
    }


def build_history(
    *,
    header: dict[str, Any],
    runs_dir: Path,
    current_metrics: dict[str, Any],
) -> dict[str, Any]:
    """Build permanent execution history without overwriting prior snapshots.

    Args:
        header (dict[str, Any]): Current dashboard header.
        runs_dir (Path): ``history/previous_runs`` directory.
        current_metrics (dict[str, Any]): Current-run metric snapshot.

    Returns:
        dict[str, Any]: History payload including trend series.
    """
    entries: list[dict[str, Any]] = []
    if runs_dir.is_dir():
        for child in sorted(runs_dir.iterdir()):
            if child.is_dir() and child.name != header.get("run_id"):
                entries.append(_historical_run_entry(child))
    current = {
        "run_id": header["run_id"],
        "timestamp": header.get("timestamp"),
        "commit_sha": header.get("commit_sha"),
        "dataset_version": current_metrics.get("dataset_hash"),
        "model_and_prompt_versions": current_metrics.get("model"),
        "validator_version": current_metrics.get("validator_version"),
        "changes_introduced": current_metrics.get("changes_introduced")
        or "t61u diagnostic evaluation; reporting contract update",
        "configurations_executed": current_metrics.get("configurations_executed"),
        "metrics": current_metrics,
        "failures": current_metrics.get("failures"),
        "remaining_blockers": "eligible_core=0; corpus hash drift; dual review unavailable",
        "historical_reference": False,
    }
    current["metrics"] = {
        **current_metrics,
        "citation_label": None,
        "citation_accuracy": current_metrics.get("best_citation_validity"),
    }
    run_ids = {item["run_id"] for item in entries}
    if current["run_id"] not in run_ids:
        entries.append(current)
    else:
        entries = [
            current if item["run_id"] == current["run_id"] else item for item in entries
        ]
    current_hash = current_metrics.get("dataset_hash")
    flags = [
        "Dataset hash drift, unfrozen prompts, and diagnostic labels make some historical scores non-comparable.",
        "Historical reference results are never substituted for current-run metrics.",
    ]
    for item in entries:
        historical_hash = item.get("dataset_version")
        if (
            item.get("historical_reference")
            and historical_hash
            and current_hash
            and historical_hash != current_hash
        ):
            flags.append(
                f"{item.get('run_id')} uses a different dataset hash and is not comparable."
            )
        if item.get("historical_reference") and item.get("commit_sha") not in (
            None,
            header.get("commit_sha"),
        ):
            flags.append(
                f"{item.get('run_id')} uses a different commit SHA and is labeled historical."
            )
    trends = {
        "citation_validity": [],
        "impact_detection_f1": [],
        "graphify_retrieval_f1": [
            {
                "run_id": header["run_id"],
                "value": current_metrics.get("graphify_held_out_f1"),
            }
        ],
        "oasdiff_classification_accuracy": [
            {
                "run_id": header["run_id"],
                "value": current_metrics.get("oasdiff_o3_accuracy"),
            }
        ],
        "truncation": [
            {
                "run_id": header["run_id"],
                "value": current_metrics.get("query_truncated_cases"),
            }
        ],
        "latency": [],
        "cost": [{"run_id": header["run_id"], "value": None}],
    }
    for item in entries:
        metrics = item.get("metrics") or {}
        citation_value = (
            current_metrics.get("best_citation_validity")
            if not item.get("historical_reference")
            else metrics.get("citation_accuracy")
        )
        latency_value = (
            current_metrics.get("latency_p50_ms")
            if not item.get("historical_reference")
            else metrics.get("latency_p50_ms")
        )
        trends["citation_validity"].append(
            {"run_id": item.get("run_id"), "value": _metric(citation_value)}
        )
        trends["impact_detection_f1"].append(
            {"run_id": item.get("run_id"), "value": _metric(metrics.get("f1"))}
        )
        trends["latency"].append(
            {"run_id": item.get("run_id"), "value": _metric(latency_value)}
        )
    return {
        "runs": entries,
        "trends": trends,
        "comparability_flags": flags,
        "default_comparison": {
            "left": next(
                (
                    item.get("run_id")
                    for item in entries
                    if item.get("historical_reference")
                ),
                None,
            ),
            "right": header["run_id"],
        },
    }


def build_decisions(architecture: dict[str, Any]) -> dict[str, Any]:
    """Build independent architecture recommendations from current evidence.

    Args:
        architecture (dict[str, Any]): Current architecture decision matrix.

    Returns:
        dict[str, Any]: Decision-center payload.
    """
    graphify = architecture.get("graphify") or {}
    oasdiff = architecture.get("oasdiff") or {}
    decisions = {
        "existing_rag": {
            "decision": "RETAIN",
            "supporting_evidence": (
                "Config A remains the minimum effective architecture while "
                "acceptance P/R/F1 stay unavailable."
            ),
            "measured_incremental_value": "Baseline exploratory citations and latency only.",
            "remaining_limitations": "eligible_core=0; corpus hash drift.",
            "integration_complexity": "Already implemented.",
            "maintenance_cost": "Current production RAG path.",
            "performance_impact": "Exploratory ShopNova latency is recorded.",
            "evidence_confidence": "exploratory",
            "required_next_actions": "Freeze dual-reviewed ground truth before acceptance scoring.",
        },
        "graphify": {
            "decision": graphify.get("decision") or "DEFER",
            "supporting_evidence": graphify.get("measured_benefits"),
            "measured_incremental_value": graphify.get("measured_benefits"),
            "remaining_limitations": graphify.get("limitations"),
            "integration_complexity": "Production adapter remains #731 work.",
            "maintenance_cost": graphify.get("costs"),
            "performance_impact": graphify.get("costs"),
            "evidence_confidence": graphify.get("evidence_quality"),
            "required_next_actions": "Keep Graphify evaluation-only. Do not ADOPT.",
        },
        "oasdiff": {
            "decision": oasdiff.get("decision") or "IMPROVE",
            "supporting_evidence": oasdiff.get("measured_benefits"),
            "measured_incremental_value": oasdiff.get("measured_benefits"),
            "remaining_limitations": oasdiff.get("limitations"),
            "integration_complexity": "Production mapper stays on Accepted ADR 0021.",
            "maintenance_cost": oasdiff.get("costs"),
            "performance_impact": oasdiff.get("costs"),
            "evidence_confidence": oasdiff.get("evidence_quality"),
            "required_next_actions": "Improve evaluation mapping; do not change classify.py.",
        },
        "combined": {
            "decision": "DEFER",
            "supporting_evidence": (
                "H1/H2 runtime hybrids exist, but acceptance evidence is unavailable."
            ),
            "measured_incremental_value": "Runtime fixture probes only.",
            "remaining_limitations": "No frozen dataset revision pairs on ShopNova.",
            "integration_complexity": "Combines two unaccepted evaluation paths.",
            "maintenance_cost": "Higher than Config A.",
            "performance_impact": "Hybrid latency is recorded on runtime fixtures.",
            "evidence_confidence": "runtime_verification",
            "required_next_actions": "Do not combine Graphify and oasdiff in production from diagnostic evidence.",
        },
        "deterministic": {
            "decision": "REASSESS",
            "supporting_evidence": graphify.get("simpler_alternative"),
            "measured_incremental_value": graphify.get("simpler_alternative"),
            "remaining_limitations": "G6 selected-evidence F1 remains below G3.",
            "integration_complexity": "Lower operational cost than Graphify CLI.",
            "maintenance_cost": "Lower than Graphify graph storage.",
            "performance_impact": "G6 is faster than Graphify variants.",
            "evidence_confidence": "diagnostic",
            "required_next_actions": "Keep deterministic extraction as an evaluation alternative.",
        },
        "external_toolchain": {
            "decision": "INCONCLUSIVE",
            "supporting_evidence": "Config G remains fail-closed without a live MCP session.",
            "measured_incremental_value": None,
            "remaining_limitations": "Live Graphify/Claude Code/Jira MCP execution is unwired.",
            "integration_complexity": "Requires external credentials and sessions.",
            "maintenance_cost": "UNKNOWN",
            "performance_impact": None,
            "evidence_confidence": "blocked",
            "required_next_actions": "Do not simulate unavailable integrations.",
        },
    }
    for key, item in decisions.items():
        if item["decision"] not in ALLOWED_DECISIONS:
            item["decision"] = "INCONCLUSIVE"
        if key == "graphify" and item["decision"] == "ADOPT":
            item["decision"] = "DEFER"
    return decisions


def enrich_dashboard(
    dashboard: dict[str, Any],
    *,
    commit_sha: str,
    runs: dict[str, dict[str, Any]],
    feature: dict[str, Any],
    shopnova: dict[str, Any],
    private_corpus: dict[str, Any],
    public_manifest: dict[str, Any],
    public_manifest_hash: str | None,
    gt: dict[str, Any],
    summary: dict[str, Any],
    variants: dict[str, Any],
    resources: dict[str, Any],
    diagnosis: dict[str, Any],
    cli: dict[str, Any],
    controlled: dict[str, Any],
    split: dict[str, Any],
    variant_rows: list[dict[str, Any]],
    customer: dict[str, Any],
    pricing: dict[str, Any],
    distribution: dict[str, Any],
    adoption: dict[str, Any],
    history_dir: Path,
) -> dict[str, Any]:
    """Attach permanent dashboard contract fields to the report payload.

    Args:
        dashboard (dict[str, Any]): Base dashboard payload.
        commit_sha (str): Pinned commit SHA.
        runs (dict[str, dict[str, Any]]): Exploratory runs.
        feature (dict[str, Any]): Competitor feature matrix.
        shopnova (dict[str, Any]): ShopNova metadata.
        private_corpus (dict[str, Any]): Allowlisted private metadata.
        public_manifest (dict[str, Any]): Public OpenAPI manifest.
        public_manifest_hash (str | None): Public manifest hash.
        gt (dict[str, Any]): Ground-truth status.
        summary (dict[str, Any]): Latest investigation summary.
        variants (dict[str, Any]): oasdiff variant artifact.
        resources (dict[str, Any]): Graphify resources.
        diagnosis (dict[str, Any]): Public OpenAPI diagnosis.
        cli (dict[str, Any]): Standalone CLI artifact.
        controlled (dict[str, Any]): Controlled-change summary.
        split (dict[str, Any]): Graphify split artifact.
        variant_rows (list[dict[str, Any]]): G1–G6 rows.
        customer (dict[str, Any]): Customer matrix.
        pricing (dict[str, Any]): Pricing matrix.
        distribution (dict[str, Any]): Distribution matrix.
        adoption (dict[str, Any]): Adoption matrix.
        history_dir (Path): Previous-runs directory.

    Returns:
        dict[str, Any]: Dashboard payload with permanent contract fields.
    """
    header = build_header(commit_sha=commit_sha, summary=summary, runs=runs)
    kpis = build_kpis(
        comparison=dashboard.get("configuration_comparison") or {},
        runs=runs,
        eligible_core=int((dashboard.get("manifest") or {}).get("eligible_core") or 0),
    )
    architecture = dashboard.get("architecture_decision_matrix") or {}
    datasets = build_datasets(
        shopnova=shopnova,
        private_corpus=private_corpus,
        public_manifest=public_manifest,
        public_manifest_hash=public_manifest_hash,
        gt=gt,
        controlled=controlled,
        split=split,
    )
    current_metrics = {
        "dataset_hash": shopnova.get("corpus_sha256"),
        "model": (runs.get("A") or {}).get("chat_model"),
        "validator_version": "citation-validator-unchanged",
        "configurations_executed": [
            cid
            for cid, payload in runs.items()
            if payload.get("measured") is True or payload.get("status")
        ],
        "best_citation_validity": kpis.get("best_citation_validity"),
        "graphify_held_out_f1": (summary.get("graphify_variants") or {})
        .get("G1", {})
        .get("held_out_retrieval", {})
        .get("f1"),
        "oasdiff_o3_accuracy": ((variants.get("O3") or {}).get("controlled_metrics") or {}).get(
            "accuracy"
        ),
        "query_truncated_cases": (runs.get("B") or {}).get("query_truncated_cases"),
        "latency_p50_ms": (runs.get("A") or {}).get("latency_p50_ms"),
        "failures": [
            cid
            for cid, payload in runs.items()
            if str(payload.get("status") or "").startswith("blocked")
        ],
        "precision": None,
        "recall": None,
        "f1": None,
        "changes_introduced": (
            "t153u evaluation-only code-dependency evidence correction and "
            "Ground Truth REVIEW_READY packets; LLM configurations were not rerun"
            if str(summary.get("run_label") or "") == "t153u"
            else "t143u targeted Graphify, oasdiff, Ground Truth, and dashboard "
            "improvements; LLM configurations were not rerun"
            if str(summary.get("run_label") or "") == "t143u"
            else "t137u post-merge DeepSeek OpenRouter rerun of Config A/B/C/E/H1/H2; "
            "native Graphify official Ollama backend qwen2.5-coder:7b; "
            "DeepSeek-via-OpenRouter reported as NOT_SUPPORTED"
            if str(summary.get("run_label") or "") == "t137u"
            else "t103u DeepSeek OpenRouter rerun of Config A/B/C/E/H1/H2; native "
            "Graphify DeepSeek-via-OpenRouter reported as NOT_SUPPORTED"
            if str(summary.get("run_label") or "") == "t103u"
            else "t81u remaining Graphify validation; semantic construction, documented "
            "native agent workflow, evaluation-only evidence mapping, and blocked "
            "LLM reruns"
            if str(summary.get("run_label") or "") == "t81u"
            else "t76u Graphify native-workflow investigation; reporting contract update"
            if str(summary.get("run_label") or "") == "t76u"
            else "t61u diagnostic evaluation; reporting contract update"
        ),
    }
    dashboard.update(
        {
            "tabs": list(TABS),
            "tab_labels": dict(TAB_LABELS),
            "header": header,
            "kpis": kpis,
            "short_config_names": dict(SHORT_CONFIG_NAMES),
            "incremental_comparisons": build_incremental_comparisons(
                dashboard.get("configuration_comparison") or {}
            ),
            "graphify_experiments": build_graphify_experiments(
                variant_rows=variant_rows,
                runs=runs,
                resources=resources,
            ),
            "oasdiff_scenarios": build_oasdiff_scenarios(variants),
            "oasdiff_pipeline": build_oasdiff_pipeline(
                diagnosis=diagnosis,
                cli=cli,
                variants=variants,
                controlled=controlled,
            ),
            "competitor_overview": build_competitor_overview(
                feature=feature,
                customer=customer,
                pricing=pricing,
                distribution=distribution,
                adoption=adoption,
            ),
            "datasets": datasets,
            "history": build_history(
                header=header,
                runs_dir=history_dir,
                current_metrics=current_metrics,
            ),
            "decisions": build_decisions(architecture),
            "capability_keys": list(COMPETITOR_CAPABILITY_KEYS),
            "adoption_guardrail": (
                "Do not automatically recommend adoption when acceptance evidence "
                "is unavailable."
            ),
        }
    )
    return dashboard


def current_results_manifest(dashboard: dict[str, Any]) -> dict[str, Any]:
    """Return the canonical current-results manifest.

    Args:
        dashboard (dict[str, Any]): Enriched dashboard payload.

    Returns:
        dict[str, Any]: Manifest consumed by reporting tests and later runs.
    """
    header = dashboard.get("header") or {}
    return {
        "canonical_dashboard": CANONICAL_DASHBOARD,
        "run_id": header.get("run_id"),
        "timestamp": header.get("timestamp"),
        "commit_sha": header.get("commit_sha"),
        "overall_status": header.get("overall_status"),
        "issue": 733,
        "tabs": list(TABS),
        "acceptance_eligible_cases": (dashboard.get("kpis") or {}).get(
            "acceptance_eligible_cases"
        ),
        "best_impact_detection_f1": None,
        "dataset_version": "shopnova.v1",
        "dataset_sha256": (dashboard.get("graphify_t143u_current") or {}).get(
            "dataset_sha256"
        ),
        "configuration": (
            "t153u evidence-contract diagnostics; t143u Graphify file-retrieval "
            "scores remain labeled current for those measurements; last-measured "
            "t137u LLM scores historical"
        ),
        "tool_version": {
            "graphify": "0.9.130",
            "oasdiff": "tufin/oasdiff:v1.44.0",
        },
        "evaluation_mode": "TARGETED_DIAGNOSTIC",
        "sample_size": {
            "graphify_held_out": 15,
            "oasdiff_controlled_executed": 28,
            "llm_configurations": "not rerun",
        },
        "evidence_category": [
            "DIAGNOSTIC",
            "REAL_API_CONTROLLED_CHANGES",
            "BLOCKED",
            "NOT_APPLICABLE",
        ],
        "ground_truth_approval_status": "draft",
    }


def history_snapshot(dashboard: dict[str, Any]) -> dict[str, Any]:
    """Return a compact immutable snapshot for the current run.

    Args:
        dashboard (dict[str, Any]): Enriched dashboard payload.

    Returns:
        dict[str, Any]: History snapshot persisted under previous_runs.
    """
    header = dashboard.get("header") or {}
    kpis = dashboard.get("kpis") or {}
    return {
        "run_id": header.get("run_id"),
        "timestamp": header.get("timestamp"),
        "commit_sha": header.get("commit_sha"),
        "overall_status": header.get("overall_status"),
        "kpis": kpis,
        "decisions": {
            key: (dashboard.get("decisions") or {}).get(key, {}).get("decision")
            for key in DECISION_KEYS
        },
        "historical_reference": False,
    }


def validate_report_consistency(
    *,
    html: str,
    dashboard: dict[str, Any],
    current_manifest: dict[str, Any],
    a_run: dict[str, Any],
) -> None:
    """Fail closed when the generated report disagrees with source artifacts.

    Args:
        html (str): Generated dashboard HTML.
        dashboard (dict[str, Any]): Embedded dashboard payload.
        current_manifest (dict[str, Any]): Current-results manifest.
        a_run (dict[str, Any]): Current Config A exploratory artifact.

    Raises:
        ValueError: If required contract fields or metrics are inconsistent.
    """
    if dashboard.get("tabs") != list(TABS):
        raise ValueError("dashboard tabs do not match the permanent contract")
    for tab in TABS:
        if f'id="{tab}"' not in html:
            raise ValueError(f"missing tab page: {tab}")
    heatmap = dashboard.get("heatmap") or {}
    if len(heatmap.get("capabilities") or []) != len(COMPETITOR_CAPABILITY_KEYS):
        raise ValueError("heatmap does not preserve the complete capability matrix")
    competitor_ids = {row.get("id") for row in heatmap.get("competitors") or []}
    if "Kernector" not in competitor_ids:
        raise ValueError("heatmap is missing the Kernector column")
    expected = f"{a_run.get('claim_citation_valid')}/{a_run.get('claim_citation_total')}"
    if expected not in html and expected.replace("/", " of ") not in html:
        if expected not in json.dumps(dashboard):
            raise ValueError("Config A citation counts do not match the source artifact")
    if current_manifest.get("run_id") != (dashboard.get("header") or {}).get("run_id"):
        raise ValueError("current-results manifest run_id does not match the dashboard")
    if (dashboard.get("kpis") or {}).get("best_impact_detection_f1") is not None:
        raise ValueError("impact-detection F1 must stay null without acceptance evidence")
    if "Citation validity is not impact-detection accuracy" not in html:
        raise ValueError("dashboard must distinguish citation validity from impact detection")
    run_id = str((dashboard.get("header") or {}).get("run_id") or "")
    if run_id.startswith("733-t143u-") or run_id.startswith("733-t153u-"):
        graphify_page = html[html.find('id="graphify"') : html.find('id="oasdiff"')]
        history_page = html[html.find('id="history"') : html.find('id="decision"')]
        if "t137u post-merge DeepSeek OpenRouter rerun" in graphify_page:
            raise ValueError("historical t137u Graphify results must not appear as current")
        if "t137u post-merge DeepSeek OpenRouter rerun" not in history_page:
            raise ValueError("historical t137u Graphify results must appear on History")
        if "t143u current Graphify diagnostics" not in graphify_page:
            raise ValueError("current Graphify section must use t143u artifacts")
        if "O3 eval.compat.v2 classifies public 5/5 and controlled 28/28" in html:
            raise ValueError("historical O3 28/28 must not be presented as current")
        complexity = str(dashboard.get("architectural_complexity") or "")
        if "t143u combined architecture: DEFER" not in complexity:
            raise ValueError("current combined architecture must be DEFER")
        if "t137u combined architecture: RETAIN" in complexity:
            raise ValueError("historical t137u RETAIN must not be the current combined decision")
        if "Graphify file-retrieval F1 is not Change Impact F1" not in html:
            raise ValueError("dashboard must distinguish Graphify retrieval F1 from Change Impact F1")
        if (dashboard.get("kpis") or {}).get("best_impact_detection_f1") is not None:
            raise ValueError("acceptance impact F1 must stay null")
        oasdiff_page = html[html.find('id="oasdiff"') : html.find('id="competitors"')]
        if "evaluation-side exact=28" not in oasdiff_page and "28/28" not in oasdiff_page:
            raise ValueError("current oasdiff evaluation exact must be 28/28")
        if "production ADR 0021 exact=24" not in oasdiff_page and "24/28" not in oasdiff_page:
            raise ValueError("production ADR 0021 exact must remain 24/28")
        if "Valid historical pairs for accuracy are 1/5" not in oasdiff_page:
            raise ValueError("valid historical pairs must be reported as 1/5")
        if "CLI execution of 5/5 public pairs is not accuracy scoring" not in oasdiff_page:
            raise ValueError("5/5 CLI execution must not be presented as accuracy")
        if "Historical F1 is undefined because no valid positive label exists" not in html:
            raise ValueError("historical F1 must stay undefined")
        if "Historical 2-case hybrid runtime probes" not in oasdiff_page:
            raise ValueError("2-case hybrid results must be labeled historical")
        history_page = html[html.find('id="history"') : html.find('id="decision"')]
        if "26/28" not in history_page or "90.91%" not in history_page:
            raise ValueError("historical t137u binary metrics must remain on History")
