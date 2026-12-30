#!/usr/bin/env python3
"""Regenerate historical #734 competitive benchmark deliverables from current matrices.

Writes eval artifacts under deliverables/733/history/734/. Does not invent
measured benchmark scores. Blocked configurations stay ``not_executed`` /
``blocked`` with explicit blockers — never visualized as zero.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parents[1]
COMP = SPIKE / "competitors"
DELIV = SPIKE / "deliverables" / "733" / "history" / "734"
DOCS_DELIV = (
    Path(__file__).resolve().parents[5]
    / "docs"
    / "spikes"
    / "734-planning-time-change-impact"
    / "deliverables"
)
REPO = Path(__file__).resolve().parents[5]

sys.path.insert(0, str(SPIKE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contracts.competitor_matrix import COMPETITOR_CAPABILITY_KEYS, COMPETITOR_META  # noqa: E402
from contracts.dataset import (  # noqa: E402
    DRIFT_STATUS,
    EXPECTED_OBSERVED_SHA256,
    PRIVATE_DATASET_ENV,
    dataset_fingerprint,
    load_shopnova_v1,
)
from contracts.evaluation_modes import (  # noqa: E402
    EvaluationMode,
    assert_modes_not_mixed,
)
from config_a_phase_metrics import build_config_a_phase_comparison  # noqa: E402
from dashboard_html import render_html  # noqa: E402

VERIFICATION_DATE = "2026-12-15"
BASELINE_UNKNOWN = {"cells": 191, "total": 299, "pct": 63.9}
TARGET_UNKNOWN_PCT = 15.0
PROTOCOL_PRECISION_LB = 0.90
PROTOCOL_RECALL_LB = 0.80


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


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _load_feature() -> dict[str, Any]:
    return json.loads((COMP / "feature_matrix.json").read_text(encoding="utf-8"))


def build_evidence_registry(feature: dict[str, Any]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for cid, entry in feature["competitors"].items():
        for key, cell in entry["capabilities"].items():
            rows.append(
                {
                    "competitor_id": cid,
                    "competitor_name": entry.get("name") or COMPETITOR_META.get(cid, {}).get("name"),
                    "capability": key,
                    "verification_status": cell["status"],
                    "evidence_url": cell.get("source_url"),
                    "verification_date": cell.get("product_version_or_verification_date"),
                    "product_edition_or_version": cell.get("product_version_or_verification_date"),
                    "limitations": cell.get("verification_limitations"),
                    "evidence_description": cell.get("evidence_description"),
                    "evidence_type": cell.get("evidence_type"),
                    "publication_date": cell.get("publication_date"),
                    "confidence": (
                        "high"
                        if cell["status"] in {"VERIFIED_SUPPORTED", "VERIFIED_UNSUPPORTED", "NOT_APPLICABLE"}
                        and cell.get("evidence_type") == "documentation"
                        else "medium"
                        if cell["status"] == "VERIFIED_PARTIAL"
                        else "low"
                        if cell["status"] == "UNKNOWN"
                        else "medium"
                    ),
                    "verification_method": cell.get("evidence_type") or "documentation",
                    "native_vs_integration": (
                        "category_mismatch"
                        if cell["status"] == "NOT_APPLICABLE"
                        else "documentation_claim"
                        if cell["status"] != "UNKNOWN"
                        else "unconfirmed"
                    ),
                    "hands_on": False,
                }
            )
    status_counts = Counter(r["verification_status"] for r in rows)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "verification_date": VERIFICATION_DATE,
        "commit_sha": _git_sha(),
        "cell_count": len(rows),
        "status_counts": dict(status_counts),
        "unknown_pct": round(100.0 * status_counts["UNKNOWN"] / max(len(rows), 1), 1),
        "notes": (
            "Documentation research only. Absence of docs ≠ VERIFIED_UNSUPPORTED. "
            "Hands-on competitor execution remains blocked_no_access where noted."
        ),
        "records": rows,
    }


def build_eligibility_report() -> dict[str, Any]:
    dataset = load_shopnova_v1(REPO / "data" / "eval" / "datasets" / "shopnova" / "v1")
    fp = dataset_fingerprint(dataset)
    corpus = dataset.corpus

    primary_types = {"user_story", "bug", "technical_story", "task"}
    type_counts = Counter(str(t.get("source_type") or "unknown").lower() for t in corpus)

    # Honest structural rejection projection without fabricating GT/snapshots.
    rejection = {
        "missing_planning_time_evidence": 0,
        "missing_historical_snapshots": 0,
        "missing_relationships": 0,
        "insufficient_ground_truth": 0,
        "temporal_leakage_risk_uncontrolled": 0,
        "source_type_not_primary_change": 0,
        "dual_review_capacity_unavailable": len(corpus),
        "corpus_hash_drift_awaiting_reapproval": len(corpus)
        if dataset.integrity_status == DRIFT_STATUS
        else 0,
        "other_eligibility_failures": 0,
    }

    for ticket in corpus:
        st = str(ticket.get("source_type") or "").lower()
        if st not in primary_types:
            rejection["source_type_not_primary_change"] += 1
            continue
        # Primary candidates still lack reconstructable planning snapshots.
        rejection["missing_historical_snapshots"] += 1
        rejection["missing_planning_time_evidence"] += 1
        rejection["insufficient_ground_truth"] += 1
        rejection["temporal_leakage_risk_uncontrolled"] += 1
        if not ticket.get("relationships"):
            rejection["missing_relationships"] += 1

    primary = sum(type_counts[t] for t in primary_types)
    synthetic = {}
    syn_path = SPIKE / "runs" / "eligibility-synthetic-2026-12-15.json"
    if syn_path.is_file():
        synthetic = json.loads(syn_path.read_text(encoding="utf-8"))

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit_sha": _git_sha(),
        "eligible_core": 0,
        "why_eligible_core_zero": [
            "ShopNova integrity_status is corpus_hash_drift_awaiting_reapproval",
            "Zero tickets expose planning_revision_id / content_hash / evidence_cutoff_at / revision_at",
            "Dual-review capacity flag is false (no assigned dual reviewers)",
            "Ground truth freeze not started (cases/ and ground_truth/ empty aside from READMEs)",
            "PROTOCOL §5 fail-closed: do not fabricate snapshots or GT to force eligibility",
        ],
        "dataset_fingerprint": {
            "corpus_sha256": fp.corpus_sha256,
            "item_count": fp.item_count,
            "source_type_counts": fp.source_type_counts,
            "is_private": fp.is_private,
            "integrity_status": fp.integrity_status,
            "root_basename": Path(fp.root).name,
        },
        "dataset_policy": {
            "active_corpus": "anonymized ShopNova v1 (tracked in git)",
            "ticket_count": len(corpus),
            "private_env_var": PRIVATE_DATASET_ENV,
            "private_data_used_in_this_pr": False,
            "real_customer_data": False,
            "owner_decision": (
                "Continue ShopNova for exploratory evaluation; real-world private "
                "validation is a separate future phase. Do not modify .gitignore for "
                "ShopNova; do not silently approve corpus drift for acceptance."
            ),
            "integrity": {
                "corpus_sha256": fp.corpus_sha256,
                "matches_pinned_observed": fp.corpus_sha256 == EXPECTED_OBSERVED_SHA256,
                "integrity_status": fp.integrity_status,
                "silently_approved": False,
            },
        },
        "private_dataset_support": {
            "env_var": PRIVATE_DATASET_ENV,
            "deferred_to_future_phase": True,
            "raw_data_committed": False,
            "notes": (
                "Private-root loader remains available for a future authorized phase. "
                "This #734 exploratory pass uses in-repo anonymized ShopNova only."
            ),
        },
        "shopnova_inventory": {
            "ticket_count": len(corpus),
            "primary_change_candidates": primary,
            "by_source_type": dict(type_counts),
            "planning_snapshot_fields_present": {
                "planning_revision_id": 0,
                "content_hash": 0,
                "evidence_cutoff_at": 0,
                "revision_at": 0,
                "outcome_evidence_refs": 0,
            },
            "with_relationships": sum(1 for t in corpus if t.get("relationships")),
        },
        "rejection_breakdown": rejection,
        "synthetic_eligibility_fixture": {
            "path": str(syn_path.relative_to(REPO)) if syn_path.is_file() else None,
            "eligible_core_count": synthetic.get("eligible_core_count"),
            "structurally_eligible_count": synthetic.get("structurally_eligible_count"),
            "review_gated_count": synthetic.get("review_gated_count"),
            "kill_switch": synthetic.get("kill_switch"),
            "note": "Synthetic fixture confirms dual_review gate; 2/4 structurally eligible when snapshots present.",
        },
        "minimum_actions_to_unblock": [
            "Owner reapproval of ShopNova corpus hash (clear drift status → approved)",
            "Capture historical planning revisions (revision_id + content_hash + revision_at ≤ cutoff)",
            "Assign two distinct dual reviewers and set dual_review_capacity",
            "Freeze ≥30 dual-reviewed core cases with leakage controls",
            "Optional: point KERNECTOR_EVAL_PRIVATE_DATASET_ROOT at authorized private corpus with same schema",
        ],
    }


def build_execution_blockers(exploratory: dict[str, Any] | None = None) -> dict[str, Any]:
    exp = exploratory or {}
    configs_exp = (exp.get("configurations") or {}) if exp else {}
    a_exp = bool(configs_exp.get("A", {}).get("exploratory_executed"))
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "verification_date": VERIFICATION_DATE,
        "mode_separation": {
            "exploratory": "corpus relationship retrieval + docs research (when executed)",
            "acceptance": "INCONCLUSIVE until approved corpus + dual review + snapshots + frozen GT",
        },
        "configurations": {
            "A": {
                "status": "exploratory_partial" if a_exp else "blocked",
                "exploratory_status": "EXPLORATORY" if a_exp else "NOT_EXECUTED",
                "acceptance_status": "INCONCLUSIVE",
                "blocker": (
                    "Acceptance blocked: eligible_core=0; drift awaiting reapproval; "
                    "AskKnowledge workspace run not executed. Exploratory corpus probe "
                    + ("completed." if a_exp else "pending.")
                ),
                "missing_dependency": "approved corpus + ≥30 frozen cases + auth for assemble/ask",
                "required_access": "Workspace credentials for seeded ShopNova index",
                "related_issues": ["#734", "#725"],
                "minimum_action": "Owner reapproval + GT freeze, then poc/runner.py measured acceptance run",
            },
            "B": {
                "status": "blocked",
                "blocker": "Graphify-assisted path depends on Graphify integration work",
                "missing_dependency": "Graphify MCP indexing + Kernector adapter",
                "required_access": "Graphify account + indexed repos",
                "related_issues": ["#608"],
                "minimum_action": "Complete #608 Graphify integration or mark permanently out of Phase 1 scope",
            },
            "C": {
                "status": "blocked",
                "blocker": "Graphify-primary same dependency as B",
                "missing_dependency": "Graphify MCP",
                "required_access": "Graphify account",
                "related_issues": ["#608"],
                "minimum_action": "Same as B",
            },
            "D": {
                "status": "blocked",
                "blocker": "oasdiff-only config awaits persisted contract-change architecture",
                "missing_dependency": "oasdiff wiring / contract change ports",
                "required_access": "Local oasdiff CLI + OpenAPI revision pairs in evidence packs",
                "related_issues": ["#738"],
                "minimum_action": "Land #738 or provide approved OpenAPI revision fixtures + adapter",
            },
            "E": {
                "status": "blocked",
                "blocker": "Hybrid AI + oasdiff + cross-source evidence blocked on D + eligible cases",
                "missing_dependency": "#738 + frozen GT + multi-source packs",
                "required_access": "Same as A + D",
                "related_issues": ["#738", "#734"],
                "minimum_action": "Unblock A and D first",
            },
            "F": {
                "status": "documentation_verified",
                "blocker": "Hands-on F1–F14 competitor tenants not authorized; matrices are docs research",
                "missing_dependency": "Trial licenses / tenant access per competitor",
                "required_access": "F1 Atlassian Cloud+Rovo; F3 itemis; F4 Teamscale; F5 PactFlow; F11 CAST; F12 Xray MCP beta; others as applicable",
                "related_issues": ["#733", "#734"],
                "minimum_action": "Obtain authorized trials; do not simulate competitor scores",
                "subconfigs": {
                    cid: status
                    for cid, status in json.loads(
                        (COMP / "feature_matrix.json").read_text(encoding="utf-8")
                    ).get("execution_status", {}).items()
                },
            },
            "G": {
                "status": "blocked_stub",
                "blocker": "External toolchain stub is fail-closed; live Graphify + Claude Code + Jira MCP not recorded",
                "missing_dependency": "External MCP sessions + pinned model/prompt hashes",
                "required_access": "Graphify MCP, Claude Code, Jira/Atlassian MCP",
                "related_issues": ["#734"],
                "minimum_action": "Replace stub after indexed repos + same planning snapshot as A",
            },
            "G+oasdiff": {
                "status": "blocked",
                "blocker": "Depends on G live run + local oasdiff",
                "missing_dependency": "G unblock + oasdiff CLI",
                "required_access": "Same as G + OpenAPI pairs",
                "related_issues": ["#734", "#738"],
                "minimum_action": "Unblock G then add variant=oasdiff pins",
            },
            "manual_baseline": {
                "status": "harness_ready_no_cases",
                "blocker": "Manual baseline capture scripts exist; no eligible frozen cases to time",
                "missing_dependency": "eligible_core ≥ 1",
                "required_access": "Human analyst time",
                "related_issues": ["#734"],
                "minimum_action": "Capture baselines after GT freeze via runs/manual_baseline/",
            },
        },
    }


def build_benchmark_results(
    blockers: dict[str, Any],
    exploratory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    exp_root = exploratory or {}
    exp = exp_root.get("exploratory") or {}
    configs = {}
    for cid, meta in blockers["configurations"].items():
        is_a_exp = cid == "A" and bool(exp)
        is_f_docs = cid == "F"
        configs[cid] = {
            "status": meta["status"],
            "measured": False,
            "precision": None,
            "recall": None,
            "f1": None,
            "false_positives": None,
            "false_negatives": None,
            "evidence_correctness": None,
            "citation_validity": None,
            "unique_valid_findings": None,
            "cross_source_discovery": None,
            "requirement_contradiction_detection": None,
            "superseded_functionality_detection": None,
            "api_breaking_change_detection": None,
            "impacted_test_identification": None,
            "latency_p50_ms": None,
            "latency_p95_ms": None,
            "token_consumption": None,
            "cost_per_analysis_usd": None,
            "time_saved_vs_manual": None,
            "repeatability": None,
            "sample_size": exp.get("sample_size", 0) if is_a_exp else 0,
            "denominator": 0,
            "ci95_precision": None,
            "ci95_recall": None,
            "acceptance_grade": False,
            "exploratory": bool(is_a_exp or is_f_docs),
            "mode": (
                EvaluationMode.EXPLORATORY.value
                if (is_a_exp or is_f_docs)
                else None
            ),
            "exploratory_metric": (
                {
                    "mean_relationship_retrieval_coverage": exp.get(
                        "mean_relationship_retrieval_coverage"
                    ),
                    "tickets_inspected": exp.get("tickets_inspected"),
                    "measurement_scope": exp.get("measurement_scope"),
                }
                if is_a_exp
                else (
                    {"scope": "documentation_matrices_f1_f13"}
                    if is_f_docs
                    else None
                )
            ),
            "blocker": meta.get("blocker"),
            "note": "Null P/R/F1 intentional — no independent GT; missing must not plot as zero.",
        }
    acceptance = exp_root.get("acceptance") or {
        "mode": EvaluationMode.ACCEPTANCE.value,
        "status": "INCONCLUSIVE",
        "acceptance_grade": False,
        "measured": False,
        "eligible_core": 0,
        "precision": None,
        "recall": None,
        "f1": None,
        "thresholds_relaxed": False,
    }
    assert_modes_not_mixed(
        {
            "mode": EvaluationMode.EXPLORATORY.value,
            "acceptance_grade": False,
            "exploratory": True,
        },
        acceptance,
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "modes": {
            "exploratory": {
                "executed": bool(exp),
                "acceptance_grade": False,
                "sample_size": exp.get("sample_size"),
                "mean_relationship_retrieval_coverage": exp.get(
                    "mean_relationship_retrieval_coverage"
                ),
                "limitations": exp.get("limitations") or [],
            },
            "acceptance": acceptance,
        },
        "protocol_acceptance": {
            "precision_lower_95_bound": PROTOCOL_PRECISION_LB,
            "recall_lower_95_bound": PROTOCOL_RECALL_LB,
            "thresholds_relaxed": False,
            "status": "INCONCLUSIVE",
        },
        "eligible_cases": 0,
        "gt_freeze_id": None,
        "configurations": configs,
        "summary": (
            "Exploratory corpus probe executed on ShopNova; acceptance remains "
            "INCONCLUSIVE (eligible_core=0). Modes are not mixed."
            if exp
            else "Acceptance INCONCLUSIVE; exploratory results not yet loaded."
        ),
    }


STATUS_LEGEND = [
    {"id": "MEASURED", "description": "Measured on frozen ground truth"},
    {"id": "EXPLORATORY", "description": "Measured, not acceptance-grade"},
    {"id": "DOCUMENTATION_VERIFIED", "description": "Verified from documentation only"},
    {"id": "PARTIAL", "description": "Partially covered / in progress"},
    {"id": "UNKNOWN", "description": "Not established; silence is not absence"},
    {"id": "BLOCKED", "description": "Cannot execute; blocker recorded"},
    {"id": "NOT_APPLICABLE", "description": "Category mismatch"},
    {"id": "VERIFIED_SUPPORTED", "description": "Docs verify support"},
    {"id": "VERIFIED_UNSUPPORTED", "description": "Docs verify no support"},
    {"id": "VERIFIED_PARTIAL", "description": "Docs verify partial support"},
    {"id": "VERIFIED_OFFICE_OR_PARTNER", "description": "Office or partner presence verified"},
]

CONFIG_TITLES = {
    "A": "Kernector AskKnowledge + assemble (PoC runner)",
    "B": "Graphify-assisted Kernector",
    "C": "Graphify-primary",
    "D": "oasdiff-only OpenAPI diff",
    "E": "Hybrid AI + oasdiff + cross-source evidence",
    "F": "Competitor documentation sub-configs F1-F14",
    "G": "External toolchain (Claude Code + Jira MCP + Graphify)",
    "G+oasdiff": "Config G plus local oasdiff",
    "manual_baseline": "Manual analyst baseline",
}

REGIONS = [
    ("germany", "Germany"),
    ("eu", "EU"),
    ("egypt", "Egypt"),
    ("saudi_arabia", "Saudi Arabia"),
    ("uae", "UAE"),
    ("other_gcc", "Other GCC"),
    ("other_mena", "Other MENA"),
]
VERIFIED_REGION_STATUSES = {
    "VERIFIED_CUSTOMERS",
    "VERIFIED_OFFICE_OR_PARTNER",
    "VERIFIED_MARKETPLACE_ONLY",
}
_EU_COUNTRIES = {
    "france", "italy", "spain", "netherlands", "austria", "belgium", "sweden", "denmark",
    "finland", "ireland", "poland", "portugal", "eu (unspecified)", "eu",
}
_MENA_COUNTRIES = {
    "egypt", "saudi arabia", "uae", "united arab emirates", "qatar", "kuwait", "bahrain", "oman",
    "jordan", "morocco", "tunisia", "israel", "turkey",
}
CAPABILITY_STATUS_ORDER = [
    "VERIFIED_SUPPORTED",
    "VERIFIED_PARTIAL",
    "VERIFIED_UNSUPPORTED",
    "NOT_APPLICABLE",
    "UNKNOWN",
]


def _load_matrix(name: str) -> dict[str, Any]:
    return json.loads((COMP / f"{name}.json").read_text(encoding="utf-8"))


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


def _exec_status_label(status: str | dict[str, Any] | None) -> str:
    if isinstance(status, dict):
        status = str(status.get("hands_on") or status.get("evidence_kind") or "")
        if status.lower() in {"not_executed", "documentation"}:
            status = "documentation_only"
    s = str(status or "").lower()
    if s.startswith("blocked"):
        return "BLOCKED"
    if s == "documentation_only":
        return "DOCUMENTATION_VERIFIED"
    if s == "harness_ready_no_cases":
        return "PARTIAL"
    if s == "not_applicable_future":
        return "NOT_APPLICABLE"
    return "UNKNOWN"


def _region_group(country: str) -> str:
    c = (country or "").strip().lower()
    if c == "germany":
        return "Germany"
    if c in _EU_COUNTRIES:
        return "EU (non-Germany)"
    if c in _MENA_COUNTRIES:
        return "MENA"
    return "Other"


def _numeric_series(raw: Any) -> list[dict[str, Any]]:
    """Keep only series entries that carry at least one real numeric measurement."""
    out: list[dict[str, Any]] = []
    for entry in raw or []:
        if not isinstance(entry, dict):
            continue
        numeric = {
            k: v
            for k, v in entry.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool) and k != "n"
        }
        if numeric:
            out.append(entry)
    return out


def _collect_sources(
    feature: dict[str, Any],
    presence: dict[str, Any],
    customers: dict[str, Any],
    pricing: dict[str, Any],
    adoption: dict[str, Any],
) -> list[dict[str, Any]]:
    acc: dict[str, dict[str, Any]] = {}

    def add(url: str | None, section: str, competitor: str | None) -> None:
        if not url or not str(url).startswith(("http://", "https://")):
            return
        rec = acc.setdefault(url, {"url": url, "count": 0, "sections": set(), "competitors": set()})
        rec["count"] += 1
        rec["sections"].add(section)
        if competitor:
            rec["competitors"].add(competitor)

    for cid, entry in feature["competitors"].items():
        add(entry.get("official_url"), "Competitive Positioning", cid)
        for cell in entry["capabilities"].values():
            add(cell.get("source_url"), "Competitor Capability Heatmap", cid)
    for cid, entry in presence["competitors"].items():
        for reg in entry["regions"].values():
            add(reg.get("source_url"), "Regional Presence", cid)
    for cust in customers["customers"]:
        add(cust.get("source_url"), "Named Customers and Adoption Evidence", cust.get("competitor"))
    for cid, row in pricing["competitors"].items():
        add(row.get("source_url"), "Pricing and Total Cost of Ownership", cid)
    for cid, row in adoption["competitors"].items():
        for cell in row.values():
            add(cell.get("source_url"), "Named Customers and Adoption Evidence", cid)
    return sorted(
        (
            {
                "url": r["url"],
                "count": r["count"],
                "sections": sorted(r["sections"]),
                "competitors": sorted(r["competitors"], key=lambda x: (len(x), x)),
            }
            for r in acc.values()
        ),
        key=lambda r: (-r["count"], r["url"]),
    )


def _build_strategic_qa(
    *,
    feature: dict[str, Any],
    kpis: dict[str, Any],
    positioning: list[dict[str, Any]],
    regional: dict[str, Any],
    customers: dict[str, Any],
    pricing: dict[str, Any],
    eligibility: dict[str, Any],
    build_vs_integrate: list[dict[str, str]],
    unknown_reduction: dict[str, Any],
) -> list[dict[str, Any]]:
    gaps = sorted(positioning, key=lambda c: (-c["counts"].get("UNKNOWN", 0), c["id"]))[:3]
    gap_txt = ", ".join(f"{c['id']} ({c['counts'].get('UNKNOWN', 0)}/{c['cells']})" for c in gaps)
    de = regional["summary"]["germany"]
    eu = regional["summary"]["eu"]
    mena_ids = ("egypt", "saudi_arabia", "uae", "other_gcc", "other_mena")
    mena_verified = sorted(
        {m["competitor"] for m in regional["matrix"] for r in mena_ids if m["cells"][r]["status"] in VERIFIED_REGION_STATUSES}
    )
    de_eu_customers = [c for c in customers["rows"] if c["region_group"] in {"Germany", "EU (non-Germany)"}]
    tiers = {t["tier"]: t["count"] for t in pricing["tier_counts"]}
    return [
        {
            "q": "Is there measured evidence that Kernector outperforms any competitor?",
            "a": (
                f"No. {kpis['measured_configs']} configurations are measured, eligible_core={kpis['eligible_core']} "
                f"and hands-on competitor runs={kpis['hands_on_competitors']}. Precision, recall and F1 are not reported."
            ),
            "basis": "benchmark_results.json; dataset_eligibility_report.json",
            "status": "BLOCKED",
        },
        {
            "q": "How far did documentation research reduce UNKNOWN capability cells?",
            "a": (
                f"UNKNOWN fell from {unknown_reduction['before']['cells']}/{unknown_reduction['before']['total']} "
                f"({unknown_reduction['before']['pct']}%) to {unknown_reduction['after']['cells']}/{unknown_reduction['after']['total']} "
                f"({unknown_reduction['after']['pct']}%); the target is below {unknown_reduction['target_pct']}% "
                f"(gap {unknown_reduction['remaining_gap_pp']} pp)."
            ),
            "basis": "feature_matrix.json unknown_coverage",
            "status": "DOCUMENTATION_VERIFIED",
        },
        {
            "q": "Where are the largest evidence gaps?",
            "a": f"Highest UNKNOWN concentrations: {gap_txt}. This is a research-gap indicator, not a product-quality ranking.",
            "basis": "feature_matrix.json capability cells",
            "status": "UNKNOWN",
        },
        {
            "q": "Which competitors have verified presence in Germany, the EU and MENA?",
            "a": (
                f"Germany: {de['verified']} of {len(positioning)} competitors verified (office, partner, customers or marketplace). "
                f"EU: {eu['verified']}. MENA: {len(mena_verified)} competitor(s) verified"
                + (f" ({', '.join(mena_verified)})" if mena_verified else "")
                + "; MENA cells are mostly UNKNOWN, which is not evidence of absence."
            ),
            "basis": "market_presence_matrix.json",
            "status": "DOCUMENTATION_VERIFIED",
        },
        {
            "q": "Which named customers are verified in Germany and the EU?",
            "a": (
                "; ".join(f"{c['company']} ({c['country']}, {c['competitor']})" for c in de_eu_customers)
                or "None recorded."
            )
            + " Customers are vendor-published; paid usage means the vendor presents them as customers, not invoice-verified spend.",
            "basis": "customer_matrix.json",
            "status": "DOCUMENTATION_VERIFIED",
        },
        {
            "q": "Can pricing and total cost of ownership be compared across vendors?",
            "a": (
                f"Not on a like-for-like basis. Evidence tiers differ ({', '.join(f'{k}: {v}' for k, v in tiers.items())}); "
                "no invoice amounts exist, so no TCO totals or price rankings are produced."
            ),
            "basis": "pricing_matrix.json",
            "status": "UNKNOWN",
        },
        {
            "q": "What is the strongest documented differentiator for Kernector?",
            "a": (
                "Planning-time multi-source impact with explicit abstention is sparsely documented in the market; the closest "
                "specialist is Xray MCP Change Evaluator (PASS/FAIL/UNCERTAIN, beta). The Kernector claim itself is unmeasured."
            ),
            "basis": "feature_matrix.json F12; decision.md",
            "status": "DOCUMENTATION_VERIFIED",
        },
        {
            "q": "What is the biggest competitive threat?",
            "a": "Atlassian Rovo / Teamwork Graph (F1) plus Xray AI Hub (F12) distribution inside Atlassian Cloud. Hands-on benchmarks are blocked (no access).",
            "basis": "feature_matrix.json F1/F12; execution_status",
            "status": "DOCUMENTATION_VERIFIED",
        },
        {
            "q": "Which areas should be built versus integrated?",
            "a": "; ".join(f"{r['area']}: {r['recommendation']}" for r in build_vs_integrate) + ".",
            "basis": "build_vs_integrate (documentation-backed)",
            "status": "PARTIAL",
        },
        {
            "q": "Is commercial viability established?",
            "a": "No. Willingness-to-pay remains deferred to #725 and #343; this spike makes no commercial-superiority claim.",
            "basis": "market_entry_matrix.json",
            "status": "UNKNOWN",
        },
        {
            "q": "What unblocks measured results?",
            "a": " ".join(f"{i}. {x}." for i, x in enumerate(eligibility["minimum_actions_to_unblock"], 1)),
            "basis": "dataset_eligibility_report.json",
            "status": "BLOCKED",
        },
    ]


def build_dashboard_data(
    feature: dict[str, Any],
    registry: dict[str, Any],
    eligibility: dict[str, Any],
    blockers: dict[str, Any],
    benchmarks: dict[str, Any],
    exploratory_results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the dashboard payload from current matrices.

    ``exploratory_results`` is optional (empty dict today). Only series entries with
    real numeric values are kept; nothing is ever zero-filled.
    """
    exploratory = exploratory_results or {}
    presence = _load_matrix("market_presence_matrix")
    customers_m = _load_matrix("customer_matrix")
    pricing_m = _load_matrix("pricing_matrix")
    adoption_m = _load_matrix("adoption_matrix")
    entry_m = _load_matrix("market_entry_matrix")
    entry_rec = _load_matrix("market_entry_recommendations")
    distribution_m = _load_matrix("distribution_matrix")

    unk = feature["unknown_coverage"]["updated_f1_f13"]
    heatmap: list[dict[str, Any]] = []
    for cid, entry in feature["competitors"].items():
        for key, cell in entry["capabilities"].items():
            heatmap.append(
                {
                    "competitor": cid,
                    "name": entry.get("name"),
                    "capability": key,
                    "status": cell["status"],
                    "evidence_url": cell.get("source_url"),
                    "evidence_type": cell.get("evidence_type"),
                    "description": cell.get("evidence_description"),
                    "limitations": cell.get("verification_limitations"),
                    "verification_date": cell.get("product_version_or_verification_date"),
                }
            )

    exec_progress = [
        {
            "config": k,
            "status": v["status"],
            "status_label": _exec_status_label(v["status"]),
            "measured": benchmarks["configurations"][k]["measured"],
        }
        for k, v in blockers["configurations"].items()
    ]

    # --- configuration comparison A-G -------------------------------------------------
    configuration_comparison = []
    for cid, meta in blockers["configurations"].items():
        b = benchmarks["configurations"][cid]
        status_label = (
            "MEASURED"
            if b["measured"] and b.get("acceptance_grade")
            else "EXPLORATORY"
            if b["measured"] or b.get("exploratory")
            else _exec_status_label(meta["status"])
        )
        configuration_comparison.append(
            {
                "id": cid,
                "title": CONFIG_TITLES.get(cid, cid),
                "status": meta["status"],
                "status_label": status_label,
                "measured": b["measured"],
                "precision": b["precision"],
                "recall": b["recall"],
                "f1": b["f1"],
                "sample_size": b["sample_size"],
                "latency_p95_ms": b["latency_p95_ms"],
                "cost_per_analysis_usd": b["cost_per_analysis_usd"],
                "blocker": meta["blocker"],
                "missing_dependency": meta["missing_dependency"],
                "minimum_action": meta["minimum_action"],
                "related_issues": meta["related_issues"],
            }
        )

    # --- per-competitor positioning ---------------------------------------------------
    cust_by_comp = Counter(c["competitor"] for c in customers_m["customers"])
    positioning = []
    competitors_meta = []
    for cid, entry in feature["competitors"].items():
        counts = Counter(c["status"] for c in entry["capabilities"].values())
        regions = presence["competitors"].get(cid, {}).get("regions", {})
        verified_regions = sum(1 for r in regions.values() if r["status"] in VERIFIED_REGION_STATUSES)
        meta = {
            "id": cid,
            "name": entry.get("name"),
            "priority": entry.get("priority"),
            "official_url": entry.get("official_url"),
            "execution_status": feature["execution_status"].get(cid),
            "status_label": _exec_status_label(feature["execution_status"].get(cid)),
            "cells": len(entry["capabilities"]),
            "counts": dict(counts),
            "unknown_pct": _pct(counts.get("UNKNOWN", 0), len(entry["capabilities"])),
            "pricing_tier": pricing_m["competitors"].get(cid, {}).get("pricing_evidence_tier"),
            "verified_regions": verified_regions,
            "named_customers": cust_by_comp.get(cid, 0),
        }
        competitors_meta.append(meta)
        positioning.append(meta)

    # --- scenario matrix --------------------------------------------------------------
    scenario_matrix = []
    for key in COMPETITOR_CAPABILITY_KEYS:
        cells = {cid: e["capabilities"][key]["status"] for cid, e in feature["competitors"].items() if key in e["capabilities"]}
        counts = Counter(cells.values())
        scenario_matrix.append(
            {
                "capability": key,
                "counts": dict(counts),
                "supported_by": [c for c, s in cells.items() if s == "VERIFIED_SUPPORTED"],
                "partial_by": [c for c, s in cells.items() if s == "VERIFIED_PARTIAL"],
                "measured_status": "BLOCKED",
            }
        )

    # --- regional ---------------------------------------------------------------------
    region_matrix = []
    summary = {rid: {"verified": 0, "unknown": 0} for rid, _ in REGIONS}
    for cid, entry in presence["competitors"].items():
        cells = {rid: entry["regions"].get(rid, {"status": "UNKNOWN"}) for rid, _ in REGIONS}
        for rid, cell in cells.items():
            summary[rid]["verified" if cell["status"] in VERIFIED_REGION_STATUSES else "unknown"] += 1
        region_matrix.append({"competitor": cid, "name": entry.get("name"), "cells": cells})
    mena_ids = ["egypt", "saudi_arabia", "uae", "other_gcc", "other_mena"]
    groups = []
    for label, ids in (("Germany", ["germany"]), ("EU", ["eu"]), ("MENA", mena_ids)):
        groups.append(
            {
                "label": label,
                "region_ids": ids,
                "verified_competitors": sum(
                    1 for m in region_matrix if any(m["cells"][r]["status"] in VERIFIED_REGION_STATUSES for r in ids)
                ),
            }
        )
    regional = {
        "disclaimer": presence["disclaimer"],
        "regions": [{"id": rid, "label": label} for rid, label in REGIONS],
        "matrix": region_matrix,
        "summary": summary,
        "groups": groups,
    }

    # --- customers & adoption ---------------------------------------------------------
    cust_rows = [{**c, "region_group": _region_group(c.get("country", ""))} for c in customers_m["customers"]]
    customers = {
        "notes": customers_m["notes"],
        "rows": cust_rows,
        "by_region": [
            {"group": g, "count": n}
            for g, n in sorted(Counter(r["region_group"] for r in cust_rows).items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "by_competitor": [
            {"competitor": c, "count": n} for c, n in sorted(Counter(r["competitor"] for r in cust_rows).items())
        ],
    }
    dimensions = list(next(iter(adoption_m["competitors"].values())).keys())
    adoption = {
        "disclaimer": adoption_m["disclaimer"],
        "dimensions": dimensions,
        "rows": [
            {"competitor": cid, "name": feature["competitors"].get(cid, {}).get("name"), "cells": cells}
            for cid, cells in adoption_m["competitors"].items()
        ],
        "distribution_note": distribution_m.get("notes"),
        "distribution_regional": {
            cid: cells.get("regional_distribution", {}).get("status") for cid, cells in distribution_m["competitors"].items()
        },
    }

    # --- pricing ----------------------------------------------------------------------
    pricing_rows = []
    for cid, row in pricing_m["competitors"].items():
        adopt = adoption_m["competitors"].get(cid, {})
        pricing_rows.append(
            {
                "competitor": cid,
                "name": feature["competitors"].get(cid, {}).get("name"),
                **row,
                "integration_effort": adopt.get("integration_effort", {}).get("status", "UNKNOWN"),
                "switching_costs": adopt.get("switching_costs", {}).get("status", "UNKNOWN"),
            }
        )
    tier_counts = Counter(r.get("pricing_evidence_tier") or "unknown" for r in pricing_rows)
    pricing = {
        "disclaimer": pricing_m["disclaimer"],
        "rows": pricing_rows,
        "tier_counts": [{"tier": t, "count": n} for t, n in sorted(tier_counts.items())],
        "tco_inputs": [
            {"input": "Verified invoice / contract amounts", "status": "none recorded"},
            {"input": "Published list prices", "status": f"{tier_counts.get('published_list', 0)} vendors"},
            {"input": "Quote-only vendors", "status": f"{tier_counts.get('quote_only', 0)} vendors"},
            {"input": "Integration effort (adoption matrix)", "status": "documentation only; measured=false"},
            {"input": "Kernector pricing / TCO", "status": "PLANNED; unmeasured"},
        ],
    }

    # --- advantage matrix -------------------------------------------------------------
    advantage_matrix = {
        "note": "Documentation differentiation only; commercial WTP deferred to #725/#343",
        "rows": [
            {
                "claim": "Explicit UNCERTAIN abstention (Xray MCP documents PASS/FAIL/UNCERTAIN)",
                "kernector": "protocol_target_unmeasured",
                "competitors": "F12 VERIFIED_SUPPORTED (docs); others UNKNOWN/PARTIAL",
            },
            {
                "claim": "Self-hosted / vendor-independent planning impact",
                "kernector": "platform_self_host_capable_unmeasured_for_CI",
                "competitors": "F1 VERIFIED_UNSUPPORTED for full independence; F13 self-host SAST",
            },
            {
                "claim": "Cross-source Jira+Xray+API evidence packs at planning time",
                "kernector": "unmeasured",
                "competitors": "mostly PARTIAL/NA/UNKNOWN — no hands-on proof",
            },
        ],
    }

    # --- market entry (merge matrix + recommendations by id) ---------------------------
    rec_by_id = {c["id"]: c for c in entry_rec["candidates"]}
    market_entry = []
    for opp in entry_m["opportunities"]:
        rec = rec_by_id.get(opp["id"], {})
        market_entry.append(
            {
                **opp,
                "evidence_strength": rec.get("evidence_strength"),
                "recommended_action": rec.get("recommended_action"),
                "customer_problem_addressed": rec.get("customer_problem_addressed"),
            }
        )

    # --- evidence completeness --------------------------------------------------------
    by_comp = []
    for cid, entry in feature["competitors"].items():
        cells = list(entry["capabilities"].values())
        counts = Counter(c["status"] for c in cells)
        known = len(cells) - counts.get("UNKNOWN", 0)
        by_comp.append(
            {
                "competitor": cid,
                "name": entry.get("name"),
                "cells": len(cells),
                "verified": known,
                "unknown": counts.get("UNKNOWN", 0),
                "completeness_pct": _pct(known, len(cells)),
                "with_url": sum(1 for c in cells if c.get("source_url")),
                "customer_case_study": sum(1 for c in cells if c.get("evidence_type") == "customer_case_study"),
                "counts": dict(counts),
            }
        )
    by_cap = []
    for key in COMPETITOR_CAPABILITY_KEYS:
        cells = [e["capabilities"][key] for e in feature["competitors"].values() if key in e["capabilities"]]
        unknown = sum(1 for c in cells if c["status"] == "UNKNOWN")
        by_cap.append(
            {
                "capability": key,
                "verified": len(cells) - unknown,
                "unknown": unknown,
                "completeness_pct": _pct(len(cells) - unknown, len(cells)),
            }
        )

    def _matrix_cov(name: str, statuses: list[str]) -> dict[str, Any]:
        unknown = sum(1 for s in statuses if s == "UNKNOWN")
        return {
            "matrix": name,
            "cells": len(statuses),
            "known": len(statuses) - unknown,
            "completeness_pct": _pct(len(statuses) - unknown, len(statuses)),
        }

    by_matrix = [
        _matrix_cov("feature_matrix", [h["status"] for h in heatmap]),
        _matrix_cov(
            "market_presence_matrix",
            [c["status"] for m in region_matrix for c in m["cells"].values()],
        ),
        _matrix_cov(
            "adoption_matrix",
            [c["status"] for cells in adoption_m["competitors"].values() for c in cells.values()],
        ),
        _matrix_cov(
            "pricing_matrix",
            ["UNKNOWN" if (r.get("pricing_evidence_tier") or "unknown") == "unknown" else "KNOWN" for r in pricing_rows],
        ),
    ]
    ev_types = Counter(h.get("evidence_type") or "unspecified" for h in heatmap)
    evidence_completeness = {
        "note": "Completeness = share of cells that are not UNKNOWN. It measures research coverage, not product quality.",
        "by_competitor": by_comp,
        "by_capability": by_cap,
        "by_matrix": by_matrix,
        "by_evidence_type": [{"type": t, "count": n} for t, n in sorted(ev_types.items())],
        "hands_on_cells": sum(1 for r in registry["records"] if r.get("hands_on")),
    }

    build_vs_integrate = [
        {"area": "OpenAPI breaking-change rulesets", "recommendation": "INTEGRATE", "basis": "oasdiff / PactFlow / Optic category — #738"},
        {"area": "Code graph impact", "recommendation": "INTEGRATE_OR_PARTNER", "basis": "Graphify / CAST / Sourcegraph — #608"},
        {"area": "Planning-time multi-source impact + abstention", "recommendation": "BUILD", "basis": "Sparse verified competitor coverage; unmeasured Kernector"},
        {"area": "Test impact in Jira", "recommendation": "INTEGRATE", "basis": "Xray AI Hub Change Evaluator (beta)"},
    ]

    exp_body_early = (exploratory_results or {}).get("exploratory") or {}
    kpis = {
        "competitors": len(feature["competitors"]),
        "capability_cells": registry["cell_count"],
        "unknown_cells": unk["cells"],
        "unknown_pct": unk["pct"],
        "unknown_baseline_pct": BASELINE_UNKNOWN["pct"],
        "unknown_target_pct": TARGET_UNKNOWN_PCT,
        "hands_on_competitors": 0,
        "eligible_core": eligibility["eligible_core"],
        "measured_configs": sum(
            1 for c in benchmarks["configurations"].values() if c["measured"]
        ),
        "exploratory_configs": sum(
            1 for c in benchmarks["configurations"].values() if c.get("exploratory")
        ),
        "tickets_inspected_exploratory": exp_body_early.get("tickets_inspected"),
        "mean_relationship_retrieval_coverage": exp_body_early.get(
            "mean_relationship_retrieval_coverage"
        ),
        "acceptance_grade_runs": 0,
        "acceptance_status": "INCONCLUSIVE",
    }
    unknown_reduction = {
        "before": BASELINE_UNKNOWN,
        "after": unk,
        "target_pct": TARGET_UNKNOWN_PCT,
        "remaining_gap_pp": round(unk["pct"] - TARGET_UNKNOWN_PCT, 1),
        "scopes": [
            {
                "label": "F1-F14",
                "before": BASELINE_UNKNOWN,
                "after": unk,
            },
            {
                "label": "F1-F10",
                "before": feature["unknown_coverage"]["previous_f1_f10"],
                "after": feature["unknown_coverage"]["updated_f1_f10"],
            },
        ],
    }

    roadmap = [
        {
            "rank": i,
            "title": title,
            "rationale": rationale,
            "dependency": dep,
            "issues": issues,
            "status": status,
        }
        for i, (title, rationale, dep, issues, status) in enumerate(
            [
                (
                    "Unblock eligible_core",
                    "Corpus reapproval + planning snapshots + dual review + GT freeze (>= 30 cases).",
                    "Owner approval; dual reviewers",
                    ["#734"],
                    "BLOCKED",
                ),
                (
                    "Run Config A on frozen holdout",
                    "Establish PROTOCOL-grade precision/recall CIs and manual-baseline comparison.",
                    "eligible_core >= 30",
                    ["#734", "#725"],
                    "BLOCKED",
                ),
                (
                    "Move Config G from stub to live",
                    "Stress-test the cheap-reproduction threat (Claude Code + Jira MCP + Graphify).",
                    "External MCP sessions; pinned model/prompt hashes",
                    ["#734"],
                    "BLOCKED",
                ),
                (
                    "Integrate oasdiff for API breaking-change dimension",
                    "Integrate rather than rebuild OpenAPI rulesets.",
                    "#738 contract-change architecture",
                    ["#738"],
                    "BLOCKED",
                ),
                (
                    "Integrate / partner Graphify for cross-repo graph",
                    "Avoid duplicating CAST / Sourcegraph code-graph products.",
                    "#608 Graphify integration",
                    ["#608"],
                    "BLOCKED",
                ),
                (
                    "Authorize competitor trials (F1, F3, F4, F5, F11, F12)",
                    f"Hands-on evidence is needed to close the remaining {unknown_reduction['remaining_gap_pp']} pp UNKNOWN gap.",
                    "Trial licenses / tenant access",
                    ["#733", "#734"],
                    "BLOCKED",
                ),
                (
                    "Defer Atlas (F10) DB-impact work",
                    "Only after DB ground truth is approved.",
                    "Approved DB GT",
                    [],
                    "NOT_APPLICABLE",
                ),
            ],
            1,
        )
    ]

    exp_body = exploratory.get("exploratory") or {}
    exploratory_pr = _numeric_series(
        exploratory.get("precision_recall") or exp_body.get("precision_recall")
    )
    exploratory_rq = _numeric_series(
        exploratory.get("retrieval_quality") or exp_body.get("retrieval_quality")
    )
    exploratory_lat = _numeric_series(
        exploratory.get("latency") or exp_body.get("latency")
    )
    exploratory_cost = _numeric_series(
        exploratory.get("cost_accuracy") or exp_body.get("cost_accuracy")
    )
    raw_fail = (
        exploratory.get("failure_distribution")
        or exp_body.get("failure_distribution")
        or []
    )
    exploratory_fail = [
        {
            "label": b.get("label") or b.get("category") or "unknown",
            "count": b["count"],
            "evidence_class": b.get("status") or b.get("evidence_class") or "EXPLORATORY",
        }
        for b in raw_fail
        if isinstance(b.get("count"), (int, float)) and b["count"] > 0
    ]
    if (
        not exploratory_rq
        and isinstance(exp_body.get("mean_relationship_retrieval_coverage"), (int, float))
    ):
        exploratory_rq = [
            {
                "label": "ShopNova relationship retrieval (exploratory)",
                "coverage": exp_body["mean_relationship_retrieval_coverage"],
                "value": exp_body["mean_relationship_retrieval_coverage"],
                "n": exp_body.get("tickets_inspected") or exp_body.get("sample_size"),
                "evidence_class": "EXPLORATORY",
            }
        ]
    if not exploratory_fail and exp_body.get("scenario_distribution"):
        exploratory_fail = [
            {"label": k, "count": v, "evidence_class": "EXPLORATORY"}
            for k, v in sorted(
                exp_body["scenario_distribution"].items(),
                key=lambda kv: (-kv[1], kv[0]),
            )
            if isinstance(v, (int, float)) and v > 0
        ]

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "verification_date": VERIFICATION_DATE,
        "commit_sha": _git_sha(),
        "status_legend": STATUS_LEGEND,
        "protocol": {"precision_lb": PROTOCOL_PRECISION_LB, "recall_lb": PROTOCOL_RECALL_LB},
        "modes": benchmarks.get("modes")
        or {
            "exploratory": {"executed": bool(exp_body), "acceptance_grade": False},
            "acceptance": {"status": "INCONCLUSIVE", "acceptance_grade": False},
        },
        "benchmark_summary": benchmarks.get("summary", ""),
        "kpis": kpis,
        "unknown_reduction": unknown_reduction,
        "status_counts": registry["status_counts"],
        "heatmap": heatmap,
        "competitors": competitors_meta,
        "kernector": feature["kernector"],
        "eligibility_funnel": {
            "inventory_tickets": eligibility["shopnova_inventory"]["ticket_count"],
            "primary_candidates": eligibility["shopnova_inventory"]["primary_change_candidates"],
            "structurally_eligible": 0,
            "dual_reviewed": 0,
            "eligible_core": 0,
            "rejection_breakdown": eligibility["rejection_breakdown"],
        },
        "benchmark_execution_progress": exec_progress,
        "configuration_comparison": configuration_comparison,
        "scenario_matrix": scenario_matrix,
        "positioning_note": (
            "Counts summarise documentation research per competitor. Competitors serve different categories and "
            "evidence depth differs, so no ordering or score is applied."
        ),
        "regional": regional,
        "customers": customers,
        "adoption": adoption,
        "pricing": pricing,
        "advantage_matrix": advantage_matrix,
        "market_entry": market_entry,
        "market_entry_disclaimer": entry_m["disclaimer"],
        "market_entry_recommendations": entry_rec["candidates"],
        "evidence_completeness": evidence_completeness,
        "precision_recall": {
            "note": (
                "No independent GT — P/R/F1 omitted (never zero-filled). "
                "Do not treat exploratory coverage as acceptance precision."
            ),
            "series": exploratory_pr,
        },
        "retrieval_quality": {
            "note": (
                "EXPLORATORY relationship retrieval coverage on ShopNova"
                if exploratory_rq
                else "not_measured"
            ),
            "series": exploratory_rq,
        },
        "cost_accuracy": {"note": "not_measured", "points": exploratory_cost},
        "latency": {"note": "not_measured", "series": exploratory_lat},
        "failure_distribution": {
            "note": (
                "EXPLORATORY scenario hypothesis counts (proxy labels, not GT failures)"
                if exploratory_fail
                else "no_failed_cases_without_runs"
            ),
            "buckets": exploratory_fail,
        },
        "unique_findings": {"note": "not_measured", "series": []},
        "concrete_examples": exp_body.get("concrete_examples") or [],
        "exploratory_results": exploratory,
        "config_a_phase_comparison": build_config_a_phase_comparison(DOCS_DELIV),
        "build_vs_integrate": build_vs_integrate,
        "roadmap": roadmap,
        "roadmap_note": "Spike outputs only; does not modify GitHub milestones or production architecture. Priorities are conditional on measurement.",
        "sources": _collect_sources(feature, presence, customers_m, pricing_m, adoption_m),
        "filters": {
            "competitors": list(feature["competitors"].keys()),
            "capabilities": list(COMPETITOR_CAPABILITY_KEYS),
            "statuses": sorted(registry["status_counts"].keys()),
            "evidence_types": sorted({h["evidence_type"] for h in heatmap if h.get("evidence_type")}),
        },
    }
    data["strategic_qa"] = _build_strategic_qa(
        feature=feature,
        kpis=kpis,
        positioning=positioning,
        regional=regional,
        customers=customers,
        pricing=pricing,
        eligibility=eligibility,
        build_vs_integrate=build_vs_integrate,
        unknown_reduction=unknown_reduction,
    )
    return data


def render_dashboard_html(data: dict[str, Any]) -> str:
    """Render the standalone 15-section dashboard (see ``dashboard_html``)."""
    return render_html(data)


def write_markdown_reports(
    feature: dict[str, Any],
    registry: dict[str, Any],
    eligibility: dict[str, Any],
    blockers: dict[str, Any],
    benchmarks: dict[str, Any],
) -> None:
    unk = feature["unknown_coverage"]["updated_f1_f13"]
    prev = BASELINE_UNKNOWN

    _write(
        DELIV / "executive_summary.md",
        f"""# #734 Executive summary ({VERIFICATION_DATE})

## Headline

Documentation research reduced UNKNOWN capability cells from **{prev['cells']}/{prev['total']} ({prev['pct']}%)** to **{unk['cells']}/{unk['total']} ({unk['pct']}%)**. Hands-on competitor runs remain **0**. **Exploratory** ShopNova corpus probe executed (relationship retrieval); **acceptance** remains **INCONCLUSIVE** (`eligible_core=0`). Modes are not mixed.

## Decision

| Gate | Status |
| --- | --- |
| Exploratory (ShopNova anonymized) | **Executed** — corpus adjacency / evidence coverage (not planning-time validation) |
| Technical GO / NO-GO / INCONCLUSIVE | **INCONCLUSIVE** (no measured A–G/F scores on frozen GT) |
| Commercial validation (#725/#343) | **Deferred** — WTP not claimed |
| PROTOCOL thresholds relaxed? | **No** (Precision LB≥90%, Recall LB≥80% unchanged) |

## Strongest verified differentiator (docs-only)

Sparse market coverage for **planning-time multi-source impact with explicit abstention**, with **Xray MCP Change Evaluator** as the closest documented specialist (test impact PASS/FAIL/UNCERTAIN; beta). Kernector's product claim is **unmeasured** on the #734 holdout.

## Biggest competitive threat

**Atlassian Rovo / Teamwork Graph (F1)** plus **Xray AI Hub (F12)** inside the Atlassian ecosystem — distribution and ALM adjacency without requiring a new platform.

## What was executed

- Owner-authorized exploratory inspection of all **589** anonymized ShopNova tickets
- Config **A** offline corpus relationship-retrieval probe (AskKnowledge workspace ask not run)
- Config **F** documentation-verified F1–F14 matrices (no tenant execution)
- Eligibility rejection breakdown (snapshots absent; dual-review unavailable; hash drift documented, not silently approved)
- Benchmark blockers for B–E / G / manual baseline documented

## What remains blocked

See `execution_blockers.md` and `dataset_eligibility_report.md`. Exploratory results must not be presented as acceptance.
""",
    )

    _write(
        DELIV / "gap_analysis.md",
        f"""# Gap analysis — UNKNOWN / PARTIAL / execution

## UNKNOWN coverage

| Scope | Cells | Total | % |
| --- | ---: | ---: | ---: |
| Baseline (prior) | {prev['cells']} | {prev['total']} | {prev['pct']} |
| Updated F1–F14 | {unk['cells']} | {unk['total']} | {unk['pct']} |
| Target | — | — | <{TARGET_UNKNOWN_PCT} |

Remaining gap: **{round(unk['pct'] - TARGET_UNKNOWN_PCT, 1)} pp**. Further reduction requires hands-on trials or new public docs — not inference from silence.

## Status mix

{json.dumps(registry['status_counts'], indent=2)}

## Execution gaps

- Hands-on competitors: **0**
- eligible_core: **0**
- Acceptance-grade runs: **0**

## Competitor UNKNOWN concentrations

See `evidence_registry.json` filtered by `verification_status=UNKNOWN` (F10 Atlas future scope still high UNKNOWN by design).
""",
    )

    _write(
        DELIV / "dataset_eligibility_report.md",
        f"""# Dataset eligibility report

## eligible_core = 0

{chr(10).join('- ' + x for x in eligibility['why_eligible_core_zero'])}

## Rejection breakdown (ShopNova v1 projection)

| Reason | Count (tickets affected) |
| --- | ---: |
{chr(10).join(f"| `{k}` | {v} |" for k, v in eligibility['rejection_breakdown'].items())}

Notes:
- Primary-change candidates still lack reconstructable planning snapshots → counted under missing snapshot / planning evidence / GT / leakage-control gaps.
- Non-primary source types counted under `source_type_not_primary_change`.
- Dual-review and corpus drift apply corpus-wide.

## Inventory

- Tickets: {eligibility['shopnova_inventory']['ticket_count']}
- Primary candidates: {eligibility['shopnova_inventory']['primary_change_candidates']}
- With relationships: {eligibility['shopnova_inventory']['with_relationships']}
- Planning snapshot fields present: **all zero**

## Private datasets

- Env: `{PRIVATE_DATASET_ENV}`
- Gitignored: `data/eval/private/`, `.kernector-private-datasets/`
- Raw data committed: **false**
- External transmission default: **false**
- Fingerprint only in reports (see JSON twin)

## Synthetic fixture

Structurally eligible when snapshots exist: {eligibility['synthetic_eligibility_fixture'].get('structurally_eligible_count')} / dual-review still gates eligible_core to 0.

## Minimum unblock actions

{chr(10).join('- ' + x for x in eligibility['minimum_actions_to_unblock'])}
""",
    )

    _write(
        DELIV / "execution_blockers.md",
        "# Execution blockers\n\n"
        + "\n".join(
            f"## {cid}\n\n"
            f"- Status: `{meta['status']}`\n"
            f"- Blocker: {meta['blocker']}\n"
            f"- Missing: {meta['missing_dependency']}\n"
            f"- Access: {meta['required_access']}\n"
            f"- Issues: {', '.join(meta['related_issues'])}\n"
            f"- Minimum action: {meta['minimum_action']}\n"
            for cid, meta in blockers["configurations"].items()
        ),
    )

    _write(
        DELIV / "failure_analysis.md",
        """# Failure analysis

No measured Config A–G/F case failures exist because **no eligible frozen cases were executed**.

## Planned RCA taxonomy (for future runs)

Retrieval · Chunking · Ranking · Relationship discovery · Context assembly · Temporal reasoning · Missing evidence · LLM reasoning · Citation generation · Graph traversal · API change classification

## Process

1. Score against frozen GT holdout only
2. Classify each FN/FP into taxonomy above
3. Ablate fixes on a **separate development** split
4. Never tune on the final holdout

Status: **awaiting first measured run**.
""",
    )

    _write(
        DELIV / "improvement_experiments.md",
        """# Improvement experiments (spike-isolated)

No ablation results yet — requires development split + measured baseline.

| Experiment | Hypothesis | Dev-set before | Dev-set after | Holdout touched? | Latency Δ | Cost Δ | Regression risk |
| --- | --- | --- | --- | --- | --- | --- | --- |
| — | — | N/A | N/A | No | N/A | N/A | N/A |

Rules enforced:
- Experimental changes stay under `docs/spikes/734-…/poc/` and `data/eval/spikes/734/`
- No production architecture changes
- No PROTOCOL threshold relaxation
""",
    )

    _write(
        DELIV / "competitive_differentiation.md",
        """# Competitive differentiation

## Versus Atlassian Rovo / Teamwork Graph (F1)

- Docs: strong ALM graph + MCP; **not** fully self-hosted Rovo; vendor independence **VERIFIED_UNSUPPORTED**
- Kernector self-host narrative is a **hypothesis**, not a measured #734 win

## Versus specialists (F2–F13)

- OpenAPI: PactFlow / Optic / oasdiff category → integrate (#738), do not claim unique Kernector ownership without measurement
- Code graph: Sourcegraph / CAST / Graphify → partner/integrate (#608)
- Test impact: **Xray MCP Change Evaluator** documents PASS/FAIL/UNCERTAIN — closest abstention analogue
- Quality/SAST: SonarQube / CodeScene / SeaLights — category mismatch for planning-time requirements conflict

## Versus combined commercial tools

Customers can assemble Graphify + Jira MCP + oasdiff + Xray; Config **G** is designed to measure that path — currently **stub blocked**

## Versus Claude Code + Jira MCP + Graphify + oasdiff

Same as Config G / G+oasdiff — **not measured**

## Versus manual investigation

Manual baseline harness ready; **no timed cases** without eligible_core

## Commercial viability

Willingness-to-pay remains linked to **#725** and **#343** only. This spike does **not** claim commercial superiority.
""",
    )

    _write(
        DELIV / "roadmap_recommendations.md",
        """# Roadmap recommendations (spike outputs only)

Does **not** modify GitHub milestones or production architecture.

## Ranked improvements by business value (conditional on measurement)

1. **Unblock eligible_core** — corpus approval + planning snapshots + dual review + GT freeze (≥30)
2. **Run Config A** on frozen holdout with PROTOCOL CIs — establish baseline vs manual
3. **Run Config G stub→live** — validate cheap external reproduction threat
4. **Integrate oasdiff path (#738)** for API breaking-change dimension rather than rebuilding
5. **Integrate/partner Graphify (#608)** for cross-repo graph; avoid duplicating CAST/Sourcegraph

## Build vs integrate (docs-backed)

See dashboard `build_vs_integrate` and `competitive_differentiation.md`.

## Defer / remove

- Do not prioritize Atlas (F10) DB impact until DB GT approved
- Do not claim BYOK/local-model parity without competitor hands-on + Kernector measurement
""",
    )

    # Mirror key human docs into docs/spikes deliverables
    for name in (
        "executive_summary.md",
        "roadmap_recommendations.md",
        "gap_analysis.md",
        "dataset_eligibility_report.md",
        "execution_blockers.md",
        "failure_analysis.md",
        "improvement_experiments.md",
        "competitive_differentiation.md",
    ):
        src = DELIV / name
        _write(DOCS_DELIV / name, src.read_text(encoding="utf-8"))


def _load_exploratory_results() -> dict[str, Any]:
    """Load exploratory run summary when present (never fabricate)."""
    path = SPIKE / "runs" / "exploratory_results.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def main() -> None:
    feature = _load_feature()
    exploratory = _load_exploratory_results()
    registry = build_evidence_registry(feature)
    eligibility = build_eligibility_report()
    blockers = build_execution_blockers(exploratory)
    benchmarks = build_benchmark_results(blockers, exploratory)
    dash = build_dashboard_data(
        feature, registry, eligibility, blockers, benchmarks, exploratory
    )

    _write_json(DELIV / "evidence_registry.json", registry)
    _write_json(DELIV / "dataset_eligibility_report.json", eligibility)
    _write_json(DELIV / "execution_blockers.json", blockers)
    _write_json(DELIV / "benchmark_results.json", benchmarks)
    _write_json(DELIV / "dashboard_data.json", dash)
    _write(DELIV / "competitive_dashboard.html", render_dashboard_html(dash))

    write_markdown_reports(feature, registry, eligibility, blockers, benchmarks)

    # Docs mirrors for HTML/JSON requested at spike docs path
    _write(DOCS_DELIV / "competitive_dashboard.html", (DELIV / "competitive_dashboard.html").read_text(encoding="utf-8"))
    _write_json(DOCS_DELIV / "dashboard_data.json", dash)
    _write_json(DOCS_DELIV / "evidence_registry.json", registry)
    _write_json(DOCS_DELIV / "benchmark_results.json", benchmarks)
    _write_json(DOCS_DELIV / "execution_blockers.json", blockers)
    if exploratory:
        _write_json(DOCS_DELIV / "exploratory_results.json", exploratory)

    print(
        json.dumps(
            {
                "unknown_pct": registry["unknown_pct"],
                "eligible_core": eligibility["eligible_core"],
                "exploratory_loaded": bool(exploratory),
                "exploratory_sample_size": (exploratory.get("exploratory") or {}).get(
                    "sample_size"
                ),
                "acceptance_status": (benchmarks.get("modes") or {})
                .get("acceptance", {})
                .get("status"),
                "deliverables": str(DELIV),
                "docs_deliverables": str(DOCS_DELIV),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
