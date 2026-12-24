# #734 Final decision (2026-12-15)

## Comparison table

| Metric | Previous | Updated | Target | Remaining gap |
| --- | ---: | ---: | ---: | ---: |
| UNKNOWN cells | 191 / 299 | 76 / 299 | <15% (~45 cells) | 31 cells / 10.4 pp |
| UNKNOWN % | 63.9% | 25.4% | <15% | 10.4 pp |
| Hands-on competitors | 0 | 0 | ≥1 measured F* | blocked_no_access |
| eligible_core | 0 | 0 | ≥30 dual-reviewed | snapshots + dual review + reapproval |
| Acceptance-grade A–G runs | 0 | 0 | Protocol A + available configs | GT freeze |
| Precision LB (95% CI) | n/a | n/a (null) | ≥90% | unmeasured |
| Recall LB (95% CI) | n/a | n/a (null) | ≥80% | unmeasured |
| PROTOCOL thresholds relaxed | No | No | No | — |

Null metrics are intentional — never treat missing measurements as zero.

## Verdicts

| Gate | Result |
| --- | --- |
| Exploratory (ShopNova anonymized) | **Executed** — 589 tickets inspected; mean relationship-retrieval coverage 0.9801; Config A corpus probe + Config F docs matrices. Not acceptance-grade. |
| Technical (acceptance) | **INCONCLUSIVE** — `eligible_core=0`; no measured holdout Precision/Recall; gates not relaxed |
| Commercial validation | **Deferred** to #725 / #343 (WTP not claimed) |

Corpus hash drift remains **documented, not silently approved**. Owner authorized exploratory use of the existing anonymized ShopNova dataset; acceptance reapproval is a separate decision.

## Strongest verified differentiator (docs-only)

Planning-time multi-source impact with **explicit abstention** is sparsely documented in market; closest specialist is **Xray MCP Change Evaluator** (PASS/FAIL/UNCERTAIN, beta). Kernector claim remains **unmeasured**.

## Biggest competitive threat

**Atlassian Rovo / Teamwork Graph (F1)** + **Xray AI Hub (F12)** distribution inside Atlassian Cloud.

## Top 5 improvements (business value)

1. Clear ShopNova corpus reapproval + planning snapshots + dual-review capacity → eligible_core ≥30  
2. Freeze GT holdout and run **Config A** with PROTOCOL CIs  
3. Live **Config G** (Claude Code + Jira MCP + Graphify ± oasdiff) to stress cheap reproduction  
4. Integrate **oasdiff** path (#738) for API breaking-change dimension  
5. Partner/integrate **Graphify** (#608) for cross-repo graph rather than rebuild CAST/Sourcegraph

## GitHub tickets to close remaining gaps

| Ticket | Why |
| --- | --- |
| **#734** | Continue until measured A/G + decision upgrade from INCONCLUSIVE |
| **#725** / **#343** | Commercial WTP / packaging — do not conflate with this spike |
| **#608** | Graphify / Config B–C unblock |
| **#738** | oasdiff / Config D–E / G+oasdiff unblock |
| **#733** | Competitive matrix parent — keep F hands-on access tracking |

## Artifacts

- Archived #734 dashboard: `data/eval/spikes/734/deliverables/733/history/734/competitive_dashboard.html`
- Canonical #733 dashboard: `data/eval/spikes/734/deliverables/733/comparative_dashboard.html`
- Evidence: `evidence_registry.json`
- Eligibility: `dataset_eligibility_report.md`
- Blockers: `execution_blockers.md`
- Benchmarks (null-safe): `benchmark_results.json`
