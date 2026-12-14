# Validate Planning-Time Change Impact (Single-Team & Cross-Team)

> **Draft for owner approval.** Do not update GitHub `#734` until this body is explicitly approved.

## Objective

Validate whether **Kernector can reliably identify evidence-backed change impact at story-planning time, before implementation begins**, within a single team and across multiple teams **where verified ownership evidence exists**.

**Type:** Spike  
**Release:** MVP  
**Milestone:** Sprint 08  
**Priority:** Critical (P0)  
**Timebox:** One sprint (Phase 1)  
**Size:** XL

> Dedicated Early PoC focused on **Config A** (current Kernector capabilities on `main`). Does **not** replace `#608` (Graphify Configs B/C), `#738` (oasdiff / Config D path), `#715` (Sprint 13 production gate), or `#343` (commercial validation). Optional competitor Config E/F work is time-boxed and non-blocking for Phase 1 merge.

## Business hypothesis (primary)

Given a proposed business or technical change described in a planning-time work item, Kernector should identify, with supporting evidence and confidence:

1. Affected business requirements and capabilities
2. Affected existing work items
3. Affected automated and manual tests
4. Potential conflicts with existing requirements and implementations
5. Potential regression risks (to the extent supported by current capabilities)
6. Recommended preventive actions (when evidence supports them)

**Mandatory evaluation target:** Config A only.

**Out of Phase 1 DoD:** claiming end-to-end Graphify B/C, oasdiff-complete Config D, or full competitive matrix superiority.

## Supported scenarios

| Scenario | Expected value | Notes |
| --- | --- | --- |
| Single team, single repository | Internal dependencies, regressions, requirement conflicts | Core |
| Single team, multiple repositories | Cross-service / app / test-repo dependencies | Where evidence exists |
| Multiple teams, multiple repositories | Upstream/downstream impact across team boundaries | Separate reporting; `team_scope=unknown` when ownership unverified |
| Shared API or service | Producer/consumer impact | May be inconclusive without code/API evidence |
| Requirements-only change | Requirements, docs, tests without code diffs | Core |

Missing cross-team evidence does **not** block core single-team validation.

## Configurations

| Config | Owner | Role in `#734` |
| --- | --- | --- |
| **A — Current Kernector** (`AssembleProjectContext`, relationships, retrieve/ask, pack matchers) | `#734` | **Mandatory** Phase 1 |
| B — Graphify-assisted | `#608` | Related; not `#734` DoD |
| C — Graphify-primary | `#608` | Related; not `#734` DoD |
| D — Graphify + oasdiff | Downstream of `#608` + `#738` | Not `#734` DoD |
| E / F — competitor / external (optional) | `#734` optional time-box | Non-blocking |

Config A must use **real** product capabilities on a pinned commit. Missing capabilities are reported as product gaps, not silently patched inside the benchmark.

## Dataset

- Shared ShopNova corpus at `data/eval/datasets/shopnova/v1/`
- Pin: `c5e6d090284d21a7636f65bddc915a25a2045076`
- Include corpus, attachments, manifest, glossary, users + provenance
- Recompute / verify SHA-256; resolve `corpus_hash_drift_awaiting_reapproval` via **owner reapproval**
- **Forbidden:** reuse `#599` gold labels, judge prompts, vendor matrices, or results as `#734` GT
- Harness verification fixtures only from `#371` under `test/fixtures/project_intelligence/`

## Ground truth and leakage

- ≥30 independently dual-reviewed **core** cases (dataset floor, not statistical proof)
- Dual human GT + staged freeze; explicit evidence cut-off timestamps
- Separate prediction-input vs GT stores; adapters cannot read GT / future commits / later resolutions
- Automated temporal-leakage and architecture-boundary tests
- `team_scope=unknown` when ownership unverified — do not infer teams from names alone

## Scoring and statistics

- Hybrid per-dimension scoring (core: work items, requirements, tests, conflicts)
- Targets: Precision ≥90%; Recall ≥80%; **lower** 95% CI bounds must meet targets for statistical GO
- 139 / 246 are **estimation-precision** guides only; freeze CI method, clustering, micro/macro, abstention rules in PROTOCOL before runs
- Do not lower thresholds for Sprint 08

## Safety gates (hard fail for GO)

- Zero observed unsupported confirmed findings
- Zero observed unauthorized information exposure
- Evidence citations on every confirmed finding
- Workspace / permission isolation
- Fail-closed on missing evidence
- Dedicated adversarial + unauthorized-access cases
- Report upper confidence bounds for zero-event safety metrics

## Practical value

Measure human manual-impact-analysis baseline vs Kernector-assisted time, verification/correction effort, missed impacts, false-positive investigation effort, net savings, cost per analysis. Separate technical GO from `#343` commercial demand.

## Deliverables (Phase 1)

1. Restored issue scope (this body) + `docs/spikes/734-planning-time-change-impact/{README,PROTOCOL}.md`
2. Shared ShopNova migration + integrity notes
3. Reusable evaluation foundation under `data/eval/spikes/734/` (mergeable to `main`)
4. ≥30 dual-reviewed frozen core cases
5. Config A run report (metrics, CIs, safety, gaps, manual baseline)
6. Phase 1 decision: GO / Conditional GO / exploratory / Inconclusive
7. Roadmap notes enabling `#608` / `#738` reuse

## Decision gates

1. **Feasibility checkpoint** — ≥30 core yield, reviewers, capacity, budget (kill-switch on mandatory failures only)
2. **GT freeze** — dual review complete; leakage tests green
3. **Config A statistical + safety** — lower CI bounds + hard safety gates
4. **Merge** — foundation mergeable without B/C/D/E/F completion

## Dependencies / relationships

| Issue | Relationship |
| --- | --- |
| `#599` | Related — ShopNova source / migration coordination |
| `#371` | Related — harness verification fixtures only |
| `#608` | Related — owns Graphify B/C; consumes harness after merge; **not a blocker** |
| `#738` | Related — oasdiff path for Config D; **not a blocker** |
| `#343` | Related — commercial validation (separate) |
| `#715` | Related — later production readiness |

**Not blocked by** `#608` or `#738`.

## Out of scope (Phase 1)

- Production graduation of planning-time impact APIs (needs separate architecture decision)
- New top-level `spikes/` Python package (needs ADR + owner approval; default: do not)
- Fabricating GT, ownership, or budget numbers
- Claiming Config D complete without Graphify **and** oasdiff readiness

## ADRs

- ADR 0017 — spike isolation; skip new ADR until production GO
- ADR 0011 — project intelligence / assemble semantics for Config A
- ADR 0014 — trusted workspace context for safety cases

## Docs map

| Role | Path |
| --- | --- |
| Execution index | `docs/spikes/734-planning-time-change-impact/README.md` |
| Methodology | `docs/spikes/734-planning-time-change-impact/PROTOCOL.md` |
| Adapters / PoC orchestration | `docs/spikes/734-planning-time-change-impact/poc/` |
| Shared dataset | `data/eval/datasets/shopnova/v1/` |
| Harness + cases + GT + runs | `data/eval/spikes/734/` |
| Tests | `test/spikes/734_planning_time_change_impact/` |

## Verify

```bash
uv run pytest test/spikes/734_planning_time_change_impact/ -q
```
