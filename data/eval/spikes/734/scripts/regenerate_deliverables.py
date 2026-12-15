#!/usr/bin/env python3
"""Regenerate #734 competitive benchmark deliverables from current matrices.

Does not invent measured benchmark scores. Blocked configurations stay
``not_executed`` / ``blocked`` with explicit blockers — never visualized as zero.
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
DELIV = SPIKE / "deliverables"
DOCS_DELIV = (
    Path(__file__).resolve().parents[5]
    / "docs"
    / "spikes"
    / "734-planning-time-change-impact"
    / "deliverables"
)
REPO = Path(__file__).resolve().parents[5]

sys.path.insert(0, str(SPIKE))

from contracts.competitor_matrix import COMPETITOR_CAPABILITY_KEYS, COMPETITOR_META  # noqa: E402
from contracts.dataset import (  # noqa: E402
    DRIFT_STATUS,
    PRIVATE_DATASET_ENV,
    dataset_fingerprint,
    load_shopnova_v1,
)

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
        "private_dataset_support": {
            "env_var": PRIVATE_DATASET_ENV,
            "gitignored_roots": ["data/eval/private/", ".kernector-private-datasets/"],
            "raw_data_committed": False,
            "external_transmission_default": False,
            "local_only_processing": True,
            "approval_gates_respected": True,
            "notes": (
                "Set KERNECTOR_EVAL_PRIVATE_DATASET_ROOT to an approved local corpus "
                "layout (corpus.json + dataset_meta.json). Fingerprints only — never "
                "commit raw confidential tickets."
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


def build_execution_blockers() -> dict[str, Any]:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "verification_date": VERIFICATION_DATE,
        "configurations": {
            "A": {
                "status": "blocked",
                "blocker": "No frozen dual-reviewed GT / eligible_core=0; ShopNova drift; Config A harness ready but measured run pending",
                "missing_dependency": "approved corpus + ≥30 frozen cases + auth for assemble/ask",
                "required_access": "Workspace credentials for seeded ShopNova (or private) index",
                "related_issues": ["#734", "#725"],
                "minimum_action": "Clear corpus approval + freeze GT holdout, then run poc/runner.py",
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
                "status": "documentation_only",
                "blocker": "Hands-on F1–F13 competitor tenants not authorized; matrices are docs research",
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


def build_benchmark_results(blockers: dict[str, Any]) -> dict[str, Any]:
    configs = {}
    for cid, meta in blockers["configurations"].items():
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
            "sample_size": 0,
            "denominator": 0,
            "ci95_precision": None,
            "ci95_recall": None,
            "acceptance_grade": False,
            "exploratory": False,
            "blocker": meta["blocker"],
            "note": "Null metrics are intentional — missing measurements must not be plotted as zero.",
        }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "protocol_acceptance": {
            "precision_lower_95_bound": PROTOCOL_PRECISION_LB,
            "recall_lower_95_bound": PROTOCOL_RECALL_LB,
            "thresholds_relaxed": False,
        },
        "eligible_cases": 0,
        "gt_freeze_id": None,
        "configurations": configs,
        "summary": "No acceptance-grade or exploratory measured runs executed — eligible_core=0.",
    }


def build_dashboard_data(
    feature: dict[str, Any],
    registry: dict[str, Any],
    eligibility: dict[str, Any],
    blockers: dict[str, Any],
    benchmarks: dict[str, Any],
) -> dict[str, Any]:
    unk = feature["unknown_coverage"]["updated_f1_f13"]
    heatmap = []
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
                }
            )
    exec_progress = [
        {"config": k, "status": v["status"], "measured": benchmarks["configurations"][k]["measured"]}
        for k, v in blockers["configurations"].items()
    ]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "verification_date": VERIFICATION_DATE,
        "kpis": {
            "competitors": len(feature["competitors"]),
            "capability_cells": registry["cell_count"],
            "unknown_cells": unk["cells"],
            "unknown_pct": unk["pct"],
            "unknown_baseline_pct": BASELINE_UNKNOWN["pct"],
            "unknown_target_pct": TARGET_UNKNOWN_PCT,
            "hands_on_competitors": 0,
            "eligible_core": eligibility["eligible_core"],
            "measured_configs": sum(1 for c in benchmarks["configurations"].values() if c["measured"]),
            "acceptance_grade_runs": 0,
        },
        "unknown_reduction": {
            "before": BASELINE_UNKNOWN,
            "after": unk,
            "target_pct": TARGET_UNKNOWN_PCT,
            "remaining_gap_pp": round(unk["pct"] - TARGET_UNKNOWN_PCT, 1),
        },
        "status_counts": registry["status_counts"],
        "heatmap": heatmap,
        "eligibility_funnel": {
            "inventory_tickets": eligibility["shopnova_inventory"]["ticket_count"],
            "primary_candidates": eligibility["shopnova_inventory"]["primary_change_candidates"],
            "structurally_eligible": 0,
            "dual_reviewed": 0,
            "eligible_core": 0,
            "rejection_breakdown": eligibility["rejection_breakdown"],
        },
        "benchmark_execution_progress": exec_progress,
        "precision_recall": {
            "note": "No measured values — charts must omit or mark N/A, never zero-fill.",
            "series": [],
        },
        "cost_accuracy": {"note": "not_measured", "points": []},
        "latency": {"note": "not_measured", "series": []},
        "failure_distribution": {"note": "no_failed_cases_without_runs", "buckets": []},
        "unique_findings": {"note": "not_measured", "series": []},
        "advantage_matrix": {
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
        },
        "build_vs_integrate": [
            {"area": "OpenAPI breaking-change rulesets", "recommendation": "INTEGRATE", "basis": "oasdiff / PactFlow / Optic category — #738"},
            {"area": "Code graph impact", "recommendation": "INTEGRATE_OR_PARTNER", "basis": "Graphify / CAST / Sourcegraph — #608"},
            {"area": "Planning-time multi-source impact + abstention", "recommendation": "BUILD", "basis": "Sparse verified competitor coverage; unmeasured Kernector"},
            {"area": "Test impact in Jira", "recommendation": "INTEGRATE", "basis": "Xray AI Hub Change Evaluator (beta)"},
        ],
        "filters": {
            "competitors": list(feature["competitors"].keys()),
            "capabilities": list(COMPETITOR_CAPABILITY_KEYS),
            "statuses": sorted(registry["status_counts"].keys()),
            "evidence_types": sorted({h["evidence_type"] for h in heatmap if h.get("evidence_type")}),
        },
    }


def render_dashboard_html(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Kernector #734 Competitive Benchmark Dashboard</title>
<style>
:root {{ --bg:#0f1419; --panel:#1a2332; --text:#e7ecf3; --muted:#9aa7b8; --accent:#3d9cf0; --warn:#e6a23c; --bad:#e35d6a; --ok:#3dbf8f; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family: ui-sans-serif, system-ui, sans-serif; background:var(--bg); color:var(--text); }}
header {{ padding:1.25rem 1.5rem; border-bottom:1px solid #243044; }}
h1 {{ margin:0 0 .35rem; font-size:1.35rem; }}
.sub {{ color:var(--muted); font-size:.9rem; }}
main {{ padding:1rem 1.5rem 3rem; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:.75rem; margin-bottom:1.25rem; }}
.card {{ background:var(--panel); border-radius:10px; padding:.9rem 1rem; }}
.card .label {{ color:var(--muted); font-size:.75rem; text-transform:uppercase; letter-spacing:.04em; }}
.card .value {{ font-size:1.45rem; font-weight:650; margin-top:.2rem; }}
.filters {{ display:flex; flex-wrap:wrap; gap:.5rem; margin:1rem 0; }}
.filters select, .filters input {{ background:#121a26; color:var(--text); border:1px solid #2a3a50; border-radius:6px; padding:.4rem .55rem; }}
.heatmap {{ overflow:auto; max-height:520px; border:1px solid #2a3a50; border-radius:8px; }}
table {{ border-collapse:collapse; width:100%; font-size:.78rem; }}
th, td {{ padding:.35rem .45rem; border-bottom:1px solid #243044; text-align:left; }}
th {{ position:sticky; top:0; background:#152033; }}
.s-UNKNOWN {{ color:var(--warn); }}
.s-VERIFIED_SUPPORTED {{ color:var(--ok); }}
.s-VERIFIED_PARTIAL {{ color:var(--accent); }}
.s-VERIFIED_UNSUPPORTED {{ color:var(--bad); }}
.s-NOT_APPLICABLE {{ color:var(--muted); }}
a {{ color:var(--accent); }}
.note {{ color:var(--muted); font-size:.85rem; margin:.5rem 0 1rem; }}
.grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:1rem; }}
@media (max-width:900px) {{ .grid2 {{ grid-template-columns:1fr; }} }}
ul.compact {{ margin:.4rem 0; padding-left:1.1rem; }}
.na {{ color:var(--muted); font-style:italic; }}
</style>
</head>
<body>
<header>
  <h1>Kernector #734 Competitive Benchmark</h1>
  <div class="sub">Verification {data.get("verification_date")} · Missing measurements shown as N/A (never zero-filled)</div>
</header>
<main>
  <div class="kpis" id="kpis"></div>
  <p class="note" id="unknownNote"></p>
  <div class="filters">
    <label>Competitor <select id="fComp"><option value="">All</option></select></label>
    <label>Capability <select id="fCap"><option value="">All</option></select></label>
    <label>Status <select id="fStatus"><option value="">All</option></select></label>
    <label>Evidence <select id="fEv"><option value="">All</option></select></label>
    <input id="fSearch" placeholder="Search capability / URL"/>
  </div>
  <div class="heatmap"><table><thead><tr><th>ID</th><th>Name</th><th>Capability</th><th>Status</th><th>Evidence</th></tr></thead><tbody id="heatBody"></tbody></table></div>
  <div class="grid2" style="margin-top:1.25rem">
    <div class="card"><div class="label">Dataset eligibility funnel</div><div id="funnel"></div></div>
    <div class="card"><div class="label">Benchmark execution progress</div><div id="progress"></div></div>
  </div>
  <div class="grid2" style="margin-top:1rem">
    <div class="card"><div class="label">Build vs integrate</div><div id="bvi"></div></div>
    <div class="card"><div class="label">Advantage matrix (docs-only)</div><div id="adv"></div></div>
  </div>
  <div class="card" style="margin-top:1rem"><div class="label">Precision / recall / cost / latency</div>
    <p class="na">N/A — no measured acceptance-grade or exploratory runs (eligible_core=0).</p>
  </div>
</main>
<script>
const DATA = {payload};
function el(id){{return document.getElementById(id);}}
function fillSelect(sel, items){{ items.forEach(v=>{{const o=document.createElement('option'); o.value=v; o.textContent=v; sel.appendChild(o);}}); }}
const k=DATA.kpis;
el('kpis').innerHTML = [
  ['Competitors', k.competitors],
  ['Cells', k.capability_cells],
  ['UNKNOWN', k.unknown_cells + ' ('+k.unknown_pct+'%)'],
  ['UNKNOWN Δ', (k.unknown_baseline_pct - k.unknown_pct).toFixed(1)+' pp'],
  ['Hands-on', k.hands_on_competitors],
  ['eligible_core', k.eligible_core],
  ['Measured configs', k.measured_configs],
].map(([l,v])=>`<div class="card"><div class="label">${{l}}</div><div class="value">${{v}}</div></div>`).join('');
const ur=DATA.unknown_reduction;
el('unknownNote').textContent = `UNKNOWN before ${{ur.before.pct}}% → after ${{ur.after.pct}}% (target <${{ur.target_pct}}%; remaining gap ${{ur.remaining_gap_pp}} pp). Evidence-backed only.`;
fillSelect(el('fComp'), DATA.filters.competitors);
fillSelect(el('fCap'), DATA.filters.capabilities);
fillSelect(el('fStatus'), DATA.filters.statuses);
fillSelect(el('fEv'), DATA.filters.evidence_types);
function renderHeat(){{
  const c=el('fComp').value, cap=el('fCap').value, st=el('fStatus').value, ev=el('fEv').value, q=(el('fSearch').value||'').toLowerCase();
  const rows=DATA.heatmap.filter(r=>
    (!c||r.competitor===c)&&(!cap||r.capability===cap)&&(!st||r.status===st)&&(!ev||r.evidence_type===ev)&&
    (!q|| (r.capability+r.competitor+(r.evidence_url||'')).toLowerCase().includes(q))
  );
  el('heatBody').innerHTML = rows.map(r=>`<tr>
    <td>${{r.competitor}}</td><td>${{r.name||''}}</td><td>${{r.capability}}</td>
    <td class="s-${{r.status}}">${{r.status}}</td>
    <td>${{r.evidence_url?`<a href="${{r.evidence_url}}" target="_blank" rel="noopener">link</a>`:'—'}}</td>
  </tr>`).join('');
}}
['fComp','fCap','fStatus','fEv','fSearch'].forEach(id=>el(id).addEventListener('input', renderHeat));
renderHeat();
const f=DATA.eligibility_funnel;
el('funnel').innerHTML = `<ul class="compact">
<li>Inventory: ${{f.inventory_tickets}}</li>
<li>Primary candidates: ${{f.primary_candidates}}</li>
<li>Structurally eligible: ${{f.structurally_eligible}}</li>
<li>Dual-reviewed: ${{f.dual_reviewed}}</li>
<li>eligible_core: ${{f.eligible_core}}</li>
</ul><p class="note">Rejection keys: ${{Object.keys(f.rejection_breakdown).join(', ')}}</p>`;
el('progress').innerHTML = '<ul class="compact">'+DATA.benchmark_execution_progress.map(p=>`<li><b>${{p.config}}</b>: ${{p.status}} (measured=${{p.measured}})</li>`).join('')+'</ul>';
el('bvi').innerHTML = '<ul class="compact">'+DATA.build_vs_integrate.map(r=>`<li><b>${{r.recommendation}}</b> — ${{r.area}} <span class="note">(${{r.basis}})</span></li>`).join('')+'</ul>';
el('adv').innerHTML = '<ul class="compact">'+DATA.advantage_matrix.rows.map(r=>`<li>${{r.claim}}: Kernector=${{r.kernector}}; market=${{r.competitors}}</li>`).join('')+'</ul>';
</script>
</body>
</html>
"""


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

Documentation research reduced UNKNOWN capability cells from **{prev['cells']}/{prev['total']} ({prev['pct']}%)** to **{unk['cells']}/{unk['total']} ({unk['pct']}%)**. Hands-on competitor runs remain **0**. Measured acceptance-grade benchmarks remain **blocked** (`eligible_core=0`).

## Decision

| Gate | Status |
| --- | --- |
| Technical GO / NO-GO / INCONCLUSIVE | **INCONCLUSIVE** (no measured A–G/F scores on frozen GT) |
| Commercial validation (#725/#343) | **Deferred** — WTP not claimed |
| PROTOCOL thresholds relaxed? | **No** (Precision LB≥90%, Recall LB≥80% unchanged) |

## Strongest verified differentiator (docs-only)

Sparse market coverage for **planning-time multi-source impact with explicit abstention**, with **Xray MCP Change Evaluator** as the closest documented specialist (test impact PASS/FAIL/UNCERTAIN; beta). Kernector's product claim is **unmeasured** on the #734 holdout.

## Biggest competitive threat

**Atlassian Rovo / Teamwork Graph (F1)** plus **Xray AI Hub (F12)** inside the Atlassian ecosystem — distribution and ALM adjacency without requiring a new platform.

## What was executed

- Evidence-backed F1–F13 capability matrix refresh (no guessing → UNKNOWN kept when docs silent)
- Private dataset path support (`KERNECTOR_EVAL_PRIVATE_DATASET_ROOT`, gitignored roots)
- Eligibility rejection breakdown (ShopNova snapshots absent; dual-review unavailable; hash drift)
- Benchmark blockers for A–G / F / manual baseline documented

## What remains blocked

See `execution_blockers.md` and `dataset_eligibility_report.md`.
""",
    )

    _write(
        DELIV / "gap_analysis.md",
        f"""# Gap analysis — UNKNOWN / PARTIAL / execution

## UNKNOWN coverage

| Scope | Cells | Total | % |
| --- | ---: | ---: | ---: |
| Baseline (prior) | {prev['cells']} | {prev['total']} | {prev['pct']} |
| Updated F1–F13 | {unk['cells']} | {unk['total']} | {unk['pct']} |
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


def main() -> None:
    feature = _load_feature()
    registry = build_evidence_registry(feature)
    eligibility = build_eligibility_report()
    blockers = build_execution_blockers()
    benchmarks = build_benchmark_results(blockers)
    dash = build_dashboard_data(feature, registry, eligibility, blockers, benchmarks)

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

    print(
        json.dumps(
            {
                "unknown_pct": registry["unknown_pct"],
                "eligible_core": eligibility["eligible_core"],
                "deliverables": str(DELIV),
                "docs_deliverables": str(DOCS_DELIV),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
