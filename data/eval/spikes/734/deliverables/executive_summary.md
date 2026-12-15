# #734 Executive summary (2026-12-15)

## Headline

Documentation research reduced UNKNOWN capability cells from **191/299 (63.9%)** to **76/299 (25.4%)**. Hands-on competitor runs remain **0**. Measured acceptance-grade benchmarks remain **blocked** (`eligible_core=0`).

## Comparison table

| Metric | Previous | Updated | Target | Remaining gap |
| --- | ---: | ---: | ---: | ---: |
| UNKNOWN cells | 191 / 299 | 76 / 299 | &lt;15% (~45) | 31 cells / 10.4 pp |
| UNKNOWN % | 63.9% | 25.4% | &lt;15% | 10.4 pp |
| Hands-on competitors | 0 | 0 | ≥1 measured F* | access |
| eligible_core | 0 | 0 | ≥30 | snapshots + dual review + reapproval |
| Acceptance-grade runs | 0 | 0 | A + available | GT freeze |
| Precision / Recall LB | n/a | null | ≥90% / ≥80% | unmeasured |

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
