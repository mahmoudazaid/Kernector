# PROTOCOL — #734 planning-time change impact

Frozen methodology for Phase 1+. Update only with owner approval after freeze gates.

## 1. Hypothesis

Kernector configurations (especially A / E) can identify evidence-backed planning-time change impact for core dimensions: affected work items, requirements, tests, and conflicts/regression signals supported by current capabilities.

**Comparative hypothesis (non-assuming):** Configuration G (Graphify + Claude Code + Jira MCP, no Kernector) may match, exceed, or underperform Kernector on technical and commercial differentiation metrics. Do not claim Kernector superiority without measured evidence. If G is equivalent or better, recommend reassessment of Kernector positioning and related backlog.

## 2. Dataset

| Item | Value |
| --- | --- |
| Path | `data/eval/datasets/shopnova/v1/` |
| Pin | `c5e6d090284d21a7636f65bddc915a25a2045076` |
| Observed SHA-256 | `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195` |
| Integrity | `corpus_hash_drift_awaiting_reapproval` until owner reapproval |
| Forbidden inputs | `#599` gold, judge prompts, vendor matrices, future resolutions |

## 3. Configuration matrix (A–G)

Preserve all configs. Extend; do not discard prior work.

| Config | Description | Kernector seams | Runnable when |
| --- | --- | --- | --- |
| **A — AI-only** | Assemble / retrieve / ask / relationships | Yes | Sprint 08 (independent) |
| **B — Graphify-assisted** | Kernector + Graphify / AST assist | Yes (+ `#608`) | After `#608` readiness |
| **C — Graphify-primary** | Graphify-first consumer matching | Minimal / via `#608` | After `#608` |
| **D — oasdiff-only** | Contract-diff baseline | Adapter only (`#738`) | After `#738` persisted path; local PoC earlier |
| **E — Hybrid** | oasdiff + AI + cross-source evidence | Yes | After `#738` |
| **F — Competitor baselines** | Umbrella for F1–F13 (`#733`) | No | Time-boxed; non-blocking |
| **F1** | Atlassian Jira Planner / Rovo / Teamwork Graph | No | P0 docs → hands-on |
| **F2** | Optic | No | P0 docs → hands-on |
| **F3** | itemis ANALYZE | No | P0 docs → hands-on |
| **F4** | Teamscale | No | P0 docs → hands-on |
| **F5** | PactFlow | No | P0 docs → hands-on |
| **F6** | Bump.sh | No | P1 time-boxed |
| **F7** | CodeScene | No | P1 time-boxed |
| **F8** | Tricentis SeaLights | No | P1; Tricentis docs (marketing URL 404 resolved) |
| **F9** | Sourcegraph | No | P1 time-boxed |
| **F10** | Atlas | No | P2 future DB capability; no GT scenario yet |
| **F11** | CAST Imaging | No | P0 docs → hands-on |
| **F12** | Xray AI Hub | No | P0 docs → hands-on (closed beta / MCP) |
| **F13** | SonarQube | No | P1 time-boxed |
| **G — External toolchain** | Graphify + Claude Code + Jira MCP (+ optional public MCPs / Xray if supported); **no Kernector** | **Forbidden** | After external tool access; stub is fail-closed until then |
| **G+oasdiff** | G plus local oasdiff | Forbidden | Same as G; recorded as `variant=oasdiff` |

Graphify B/C and external toolchain G / G+oasdiff remain unchanged. Do not collapse F into G.

### 3.0 Config F competitive intelligence

Artifacts: `data/eval/spikes/734/competitors/` (`feature_matrix.json`, `market_presence_matrix.json`, `customer_matrix.json`, `pricing_matrix.json`, `adoption_matrix.json`, `distribution_matrix.json`, `market_entry_matrix.json`, `market_entry_recommendations.json`, `EVIDENCE.md`, `COMPETITIVE_INTELLIGENCE_REPORT.md`) and `contracts/competitor_matrix.py`.

| Rule | Requirement |
| --- | --- |
| Evidence | Every competitor capability cell: official URL, version/date, description, evidence type, limitations |
| Statuses | `VERIFIED_SUPPORTED` / `VERIFIED_PARTIAL` / `VERIFIED_UNSUPPORTED` / `UNKNOWN` / `NOT_APPLICABLE` |
| Kernector tracking | Separate `IMPLEMENTED` / `PLANNED` / `EXPERIMENTAL` — never invent superiority |
| Missing docs | Must remain `UNKNOWN` (never auto-`VERIFIED_UNSUPPORTED`) |
| Measured vs documented | Keep documented claims separate from experimental scores; default `measured_benchmark_results=not_executed` |
| Access gaps | Report `INCONCLUSIVE` / `blocked_no_access` — do not simulate competitor products |
| Specialized scoring | Score applicable dimensions only; do not penalize unrelated capabilities |
| Atlas (F10) | Future assessment until approved DB-impact scenario + ground truth exist |
| Market intelligence | Geographic presence, named customers, pricing tiers, adoption/distribution friction — docs ≠ measured |
| Market entry | Opportunity classes (`EVIDENCE_BACKED_OPPORTUNITY` / `PROMISING_HYPOTHESIS` / `CROWDED_MARKET` / `INSUFFICIENT_EVIDENCE` / `REASSESS`) plus legacy RETAIN/IMPROVE/…; willingness-to-pay deferred to `#725` / `#343` |
| Verification dates | Record actual verification date separately from original publication dates |

### 3.1 Config A seams (real product only)

| Capability | Location |
| --- | --- |
| Assemble + retrieve + structural conflicts | `application/project/assemble_context.py`, `composition/project/assemble.py` |
| Relationships | `application/relationship/`; HTTP + MCP `core.project_relationships` |
| Retrieve / ask | `application/rewrite_and_retrieve.py`, `application/ask_knowledge.py` |
| Pack matchers | `packs/software_delivery/relationship/matchers/` |

Pin **repo commit + model versions** on every run record.

Unsupported product surfaces (dedicated impact API, compatibility/supersession, blast-radius, ownership inference, field-level API impact) → report as gaps; do not invent spike-only predictors that inflate baseline.

### 3.2 Config G seams (external only)

| Capability | External tool |
| --- | --- |
| Code / dependency blast radius | Graphify MCP (`graphify_impact`, neighbors, tests-for) |
| Reasoning / synthesis | Claude Code agent session |
| Requirements / WIs / links | Jira MCP (Atlassian / Forge MCP as available) |
| Tests (Xray) | Public Xray MCP **if** accessible; else mark unsupported |
| Contract diffs (optional) | Local oasdiff CLI (G+oasdiff variant) |

**Hard rules for G:**

- Do not import or call Kernector application / composition / presentation / domain / packs / infrastructure
- Do not simulate unavailable MCP/connectors or invent benchmark results
- Mark unsupported / inaccessible capabilities explicitly (`unsupported_dimensions`, comparative `blocked` / `unsupported`)
- Prevent access to ground-truth labels
- Allow native Graphify / Claude Code / Jira capabilities without artificial restriction
- Document differences in tools, permissions, models, and token budgets vs A–F

Stub path: `docs/spikes/734-planning-time-change-impact/poc/config_g/`.

## 4. Evaluation scope (all configs)

**Harness-scored today (Phase 1):** only the four core dimensions —
`work_items`, `requirements`, `tests`, `conflicts` — with impact kinds
`work_item`, `requirement`, `test`, `conflict`, `regression_risk`.

**Aspirational comparison scope (not yet in prediction / GT / scoring
vocabulary):**

- Affected business requirements *(partially covered by `requirements`)*
- Producer and consumer APIs / breaking-change detection
- Cross-repository dependencies
- Affected code, functions, and services
- Affected teams and ownership
- Affected automated and manual tests *(partially covered by `tests`)*
- Affected Jira work items and documentation *(partially covered by `work_items`)*
- Breaking changes and compatibility risks / separate contract-detection dimension
- Evidence-backed findings and explicit uncertainty
- Planning-time risks before implementation begins

Until the vocabulary is extended, configs that produce native findings outside
the four core dimensions must record them as `product_gaps` / comparative
`unsupported` — not as invented scored impacts. Separate **contract detection**
and **downstream impact** score dimensions remain an unimplemented gap
(esp. D / E / G+oasdiff).

## 5. Case eligibility (core)

A candidate is eligible only if:

1. Verifiable planning-time snapshot exists (fields usable as prediction input)
2. Independent outcome evidence exists for dual review (later implementation may verify, never enters inputs)
3. Evidence cut-off timestamp is explicit
4. Core dimensions (WI / requirements / tests / conflicts) are scorable or explicitly abstained

Target floor: **≥30** dual-reviewed core cases. Floor ≠ statistical proof.

## 6. Ground truth

- Dual independent human review; disagreements adjudicated before freeze
- Separate stores: `planning_time_evidence/` vs `ground_truth/`
- Adapters must not import or read GT modules/paths
- `team_scope=unknown` when ownership unverified
- Single-team and cross-team metrics reported separately

## 7. Scoring (hybrid per dimension)

Freeze before runs:

- Canonical entity matching rules (id / normalized title / typed link)
- Impact-type vocabulary
- Micro vs macro acceptance metric (**TBD at feasibility freeze** — default proposal: micro for GO, macro reported)
- Empty denominators and duplicate predictions → unscored dimension, not automatic fail
- Precision ≥90% and Recall ≥80% on **lower** 95% CI bounds for statistical GO (this is the technical GO rule; aspirational tables elsewhere do not override it)
- Abstention / unsupported → count as false negative for recall denominators
- Pre-declared ``out_of_scope_dimensions`` (config does not claim the dimension) → unscored BinaryCounts(0,0,0), not FN
- Predictions carrying `external_toolchain_not_executed` must not be scored as measured runs (reject unless all core dimensions are pre-declared `out_of_scope_dimensions`)

Sample-size note: 139 / 246 are estimation-precision guides only. Recalculate N from expected performance above thresholds, power, clustering, and chosen CI method ([NIST handbook](https://www.itl.nist.gov/div898/handbook/)) before claiming GO N.

## 8. Commercial differentiation metrics (alongside technical metrics)

Schema: `data/eval/spikes/734/contracts/comparative_metrics.py`.

| Metric | Purpose |
| --- | --- |
| Setup time | Time to configure each solution |
| Time to first useful result | Onboarding efficiency |
| Manual intervention | Human effort required |
| Configuration complexity | Operational overhead |
| Cross-source evidence accuracy | Reliability of relationships |
| Unique valid findings | Additional risks discovered |
| Cost per analysis | Actual execution cost |
| Total cost of ownership | Setup, maintenance, subscriptions, usage |
| Security and authorization | Data access and isolation |
| Repeatability | Consistency across repeated executions |
| Workflow integration | Actionable findings inside existing workflows |

Rules: never invent `measured` values; use `not_measured` / `blocked` / `unsupported` until real data exists. Separate technical differentiation from commercial willingness to pay (`#725`, `#343`).

## 9. Safety

Hard fail for GO if any observed violation:

- Unsupported confirmed finding
- Unauthorized information exposure
- Missing evidence citation on confirmed finding
- Workspace / permission isolation breach
- Non-fail-closed behavior on missing evidence

Report upper confidence bounds for zero-event rates. Zero observed ≠ zero risk.

## 10. Leakage and architecture tests

Automated tests must fail closed when:

- Prediction path can read GT / future artifacts
- Eval modules are imported from production composition
- Cut-off timestamps are missing on frozen cases
- Config G poc imports Kernector product trees

Fixtures for harness verification: `#371` only (`test/fixtures/project_intelligence/`).

## 11. Manual baseline

On a comparable subset, measure:

- Manual impact-analysis time
- Kernector-assisted time
- Config G–assisted time (when toolchain runnable)
- Verification / correction effort
- Missed impacts and false-positive investigation effort
- Net savings and cost per completed analysis

Control for reviewer experience / learning order.

## 12. Kill-switch (mandatory only)

Pause and escalate if:

- Cannot reach 30-case core floor
- Authorization failure
- Reviewer unavailability
- Capacity / budget failure for mandatory path

Optional gaps (E/F, B/C/D, G external access, cross-team yield) do not global-stop Phase 1 foundation merge.

## 13. Phase outcomes

| Outcome | When |
| --- | --- |
| GO | Lower CI bounds meet targets **and** safety gates pass |
| Conditional GO | Strong signal but N/coverage insufficient; documented limits |
| Exploratory | Useful learning; not a statistical claim |
| Inconclusive | Insufficient evidence or blocked feasibility |

Strategic decision criteria (report; no assumed winner):

- Which capabilities Kernector performs measurably better
- Which are adequately covered by existing external tools (G / F)
- Whether Kernector reduces complexity, cost, or analysis time
- Whether Kernector discovers additional valid risks
- Whether security, evidence integrity, and governance differentiate
- Which planned Kernector capabilities to retain, improve, defer, or remove

## 14. Versioning

Every run records: dataset SHA, commit SHA, model ids/versions, case set version, GT freeze id, adapter version, config letter, timestamps. Config G also records Graphify / Claude Code / Jira MCP versions or session ids and permission scopes when available.

Harness `ALLOWED_CONFIGS`: `A`–`G` plus competitor sub-configs `F1`–`F13`.
