# Validate Planning-Time Change Impact (Single-Team & Cross-Team)

## Objective

Validate whether **Kernector can reliably identify evidence-backed change impact at story-planning time, before implementation begins**, within a single team and across multiple teams **where verified ownership evidence exists**, and whether hybrid tooling (oasdiff + AI + cross-source evidence) outperforms AI-only, oasdiff-only, Graphify/AST-assisted, competitor baselines, and an **external toolchain without Kernector** (Configuration G).

**Type:** Spike  
**Release:** MVP  
**Milestone:** Sprint 08  
**Priority:** Critical (P0)  
**Timebox:** Sprint 08 (independent configs) → complete configs that need persisted contract changes after `#738`  
**Size:** XL

> Dedicated technical benchmark. Does **not** replace `#608` (Graphify), `#715` (production accuracy gate), `#343` / `#725` (commercial validation). Competitor baselines live under **Configuration F** (F1–F13), coordinated with `#733` (not the outdated Config E designation). Keep oasdiff behind the provider-agnostic contract-change interface (`#735`–`#738`). Configuration G stays inside `#734` (no duplicate benchmark ticket).

## Business hypothesis

Given a proposed business or technical change, Kernector should identify, with supporting evidence and confidence:

1. Affected business requirements and capabilities
2. Affected producer APIs and services
3. Affected consumer components, teams and repositories
4. Affected code, functions and dependencies
5. Affected API endpoints and fields
6. Affected automated and manual tests (including Xray where evidence exists)
7. Affected documentation and existing work items
8. Potential conflicts, breaking changes, and regression risks
9. Explicit uncertainty / unsupported outcomes when evidence is insufficient

Every confirmed finding must include supporting evidence. **Do not assume the hybrid approach or Kernector is superior before obtaining evidence.** If Configuration G achieves equivalent or better measured results, explicitly recommend reassessing Kernector competitive positioning and affected backlog items.

## Supported scenarios

| Scenario | Expected value |
| --- | --- |
| Single team, single repository | Internal dependencies, regressions, requirement conflicts |
| Single team, multiple repositories | Cross-service / app / test-repo dependencies |
| Multiple teams, multiple repositories | Upstream/downstream impact across team boundaries |
| Shared API or service | Producer/consumer impact |
| Requirements-only change | Requirements, docs, tests without contract diffs |
| Two available OpenAPI revisions | Contract detection vs revisions |
| Proposed changes without a second revision | Planning-time / draft change path |
| Generated SDKs and shared HTTP wrappers | Consumer matching via wrappers/SDKs |
| Stale or incomplete specifications | Fail-closed / uncertainty handling |
| Cross-repository dependencies | Multi-repo consumer impact |
| Affected Xray tests | Traceable potentially invalidated tests |

## Configurations (extend; do not discard prior work)

Evaluate **contract detection** and **downstream impact analysis** as separate score dimensions for fair comparison.

| Config | Description | When runnable |
| --- | --- | --- |
| **A — AI-only** | Current Kernector AI / retrieve / assemble path without oasdiff | Sprint 08 (independent) |
| **B — Graphify-assisted** | Graphify or AST-assisted consumer matching (with `#608`) | After `#608` readiness |
| **C — Graphify-primary** | Graphify-primary consumer matching | After `#608` |
| **D — oasdiff-only** | Contract change detection via oasdiff adapter only | After `#738` for persisted path; local PoC may run earlier |
| **E — oasdiff + AI + cross-source evidence** | Hybrid: oasdiff contract deltas + AI + project evidence | After `#738` |
| **F — Competitor baselines** | Umbrella for F1–F13 (see `#733`) | Time-boxed; non-blocking for Phase 1 foundation merge |
| **F1** | Atlassian Jira Planner / Rovo / Teamwork Graph | P0 — docs then hands-on |
| **F2** | Optic | P0 — docs then hands-on |
| **F3** | itemis ANALYZE | P0 — docs then hands-on |
| **F4** | Teamscale | P0 — docs then hands-on |
| **F5** | PactFlow | P0 — docs then hands-on |
| **F6** | Bump.sh | P1 time-boxed |
| **F7** | CodeScene | P1 time-boxed |
| **F8** | Tricentis SeaLights | P1; Tricentis docs (marketing 404 resolved) |
| **F9** | Sourcegraph | P1 time-boxed |
| **F10** | Atlas | P2 future DB capability assessment |
| **F11** | CAST Imaging | P0 — docs then hands-on |
| **F12** | Xray AI Hub | P0 — docs then hands-on |
| **F13** | SonarQube | P1 time-boxed |
| **G — External toolchain (no Kernector)** | Graphify + Claude Code + Jira MCP (+ optional public MCPs / Xray if supported). Optional **G+oasdiff** variant. No Kernector retrieval, indexing, reasoning, orchestration, or analysis. | After external tool/credential access; stub is fail-closed until then |

**Config F rules:** evidence-backed competitive & market intelligence matrices under `data/eval/spikes/734/competitors/` (feature, market presence, customers, pricing, adoption, distribution, market entry); missing docs → `UNKNOWN` (never invent unsupported); documented claims ≠ measured scores; no simulated competitor runs; market-entry opportunity classes are hypotheses only (willingness-to-pay → `#725` / `#343`). Preserve Graphify B/C and G/G+oasdiff unchanged.

Preserve existing acceptance criteria and harness under `data/eval/spikes/734/` and `docs/spikes/734-planning-time-change-impact/`. Extend configs and case coverage without discarding prior Phase 1 foundation work.

**Fair comparison for G:** reuse `#734` dataset, GT, scenarios, metrics, and safety gates; equivalent source-data access and comparable model configs where possible; document tool/permission/model/budget differences; allow native G capabilities; block GT access; never simulate unavailable integrations or invent results; mark unsupported capabilities explicitly.

**Scheduling note:** Run independent `#734` configurations early in Sprint 08. Execute configurations that require persisted contract revisions only after `#738` completes. Dependency chain for product path: `#735 → #736 → #737 → #738 → #727`.

## Metrics (measure all)

| Metric | Notes |
| --- | --- |
| Precision / Recall | Separate contract-detection vs consumer-impact dimensions |
| False negatives / false positives | Per dimension |
| Evidence correctness | Citation validity and provenance |
| Result consistency | Repeatability across runs |
| Execution time | Wall-clock per case / suite |
| LLM token consumption and cost | Metered |
| Unsupported / uncertain outcomes | Explicit abstention quality |

### Commercial differentiation metrics (A–G)

| Metric | Purpose |
| --- | --- |
| Setup time | Time required to configure each solution |
| Time to first useful result | Onboarding efficiency |
| Manual intervention | Human effort required |
| Configuration complexity | Operational overhead |
| Cross-source evidence accuracy | Reliability of relationships |
| Unique valid findings | Additional risks discovered |
| Cost per analysis | Actual execution cost |
| Total cost of ownership | Setup, maintenance, subscriptions and usage |
| Security and authorization | Data access and isolation |
| Repeatability | Consistency across repeated executions |
| Workflow integration | Actionable findings inside existing workflows |

Schema: `data/eval/spikes/734/contracts/comparative_metrics.py`. Never invent measured values.

### Technical GO thresholds (authoritative — matches PROTOCOL §7)

| Metric | Target |
| --- | --- |
| Impact Precision | ≥90% on **lower** 95% CI bound |
| Impact Recall | ≥80% on **lower** 95% CI bound |
| Evidence traceability | 100% on confirmed findings |

`meets_phase1_targets` / `technical_go_status` enforce the 90/80 lower-bound rule above. Aspirational product metrics (e.g. API breaking-change recall, consumer-impact recall ≥90%, analysis-time reduction) are **not** technical GO gates until vocabulary and harness scoring cover them.

Document measurement methods, baselines, dataset coverage, and limitations in the run report. Treat **technical GO** and **commercial GO** (`#725`) as separate decisions.

## Dataset and ground truth

- Shared ShopNova corpus at `data/eval/datasets/shopnova/v1/`
- ≥30 dual-reviewed core cases (dataset floor)
- Dual human GT + leakage controls; adapters cannot read GT
- Forbidden: reuse `#599` gold labels/results as `#734` GT
- Harness verification fixtures from `#371` under `test/fixtures/project_intelligence/` only

## Safety gates (hard fail for technical GO)

- Zero unsupported confirmed findings
- Zero unauthorized information exposure
- Evidence citations on every confirmed finding
- Workspace / permission isolation
- Fail-closed on missing evidence

## Deliverables

1. Extended configuration matrix (A–G + F1–F13) + PROTOCOL updates
2. Reusable evaluation foundation under `data/eval/spikes/734/`
3. Config F competitor feature matrix + evidence log under `data/eval/spikes/734/competitors/`
4. Runs for independent configs in Sprint 08; hybrid/persisted configs after `#738`; F1–F5 hands-on when access exists
5. Comparative report (A–G / F as available) with separate contract vs impact scores + commercial differentiation metrics
6. Technical GO / Conditional GO / Inconclusive — **no commercial WTP claims**
7. Strategic notes: RETAIN / IMPROVE / INTEGRATE / DEFER / REASSESS market-entry hypotheses; WTP deferred to `#725` / `#343`

## Dependencies

| Issue | Relationship |
| --- | --- |
| `#735`–`#738` | Contract change foundation; `#738` gates persisted hybrid configs |
| `#608` | Graphify B/C |
| `#371` | Fixtures only |
| `#715` | Later production accuracy gate |
| `#725` / `#343` | Commercial validation (separate) |
| `#733` | Competitor Configuration F (F1–F13) coordination — not Config E |

## Docs map

| Role | Path |
| --- | --- |
| Execution index | `docs/spikes/734-planning-time-change-impact/README.md` |
| Methodology | `docs/spikes/734-planning-time-change-impact/PROTOCOL.md` |
| Config G stub | `docs/spikes/734-planning-time-change-impact/poc/config_g/` |
| Harness | `data/eval/spikes/734/` |
| Tests | `test/spikes/734_planning_time_change_impact/` |

## Verify

```bash
uv run pytest test/spikes/734_planning_time_change_impact/ -q
```
