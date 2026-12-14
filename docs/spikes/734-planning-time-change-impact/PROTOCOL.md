# PROTOCOL — #734 planning-time change impact

Frozen methodology for Phase 1. Update only with owner approval after freeze gates.

## 1. Hypothesis

Kernector (Config A) can identify evidence-backed planning-time change impact for core dimensions: affected work items, requirements, tests, and conflicts/regression signals supported by current capabilities.

## 2. Dataset

| Item | Value |
| --- | --- |
| Path | `data/eval/datasets/shopnova/v1/` |
| Pin | `c5e6d090284d21a7636f65bddc915a25a2045076` |
| Observed SHA-256 | `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195` |
| Integrity | `corpus_hash_drift_awaiting_reapproval` until owner reapproval |
| Forbidden inputs | `#599` gold, judge prompts, vendor matrices, future resolutions |

## 3. Config A seams (real product only)

| Capability | Location |
| --- | --- |
| Assemble + retrieve + structural conflicts | `application/project/assemble_context.py`, `composition/project/assemble.py` |
| Relationships | `application/relationship/`; HTTP + MCP `core.project_relationships` |
| Retrieve / ask | `application/rewrite_and_retrieve.py`, `application/ask_knowledge.py` |
| Pack matchers | `packs/software_delivery/relationship/matchers/` |

Pin **repo commit + model versions** on every run record.

Unsupported product surfaces (dedicated impact API, compatibility/supersession, blast-radius, ownership inference, field-level API impact) → report as gaps; do not invent spike-only predictors that inflate baseline.

## 4. Case eligibility (core)

A candidate is eligible only if:

1. Verifiable planning-time snapshot exists (fields usable as prediction input)
2. Independent outcome evidence exists for dual review (later implementation may verify, never enters inputs)
3. Evidence cut-off timestamp is explicit
4. Core dimensions (WI / requirements / tests / conflicts) are scorable or explicitly abstained

Target floor: **≥30** dual-reviewed core cases. Floor ≠ statistical proof.

## 5. Ground truth

- Dual independent human review; disagreements adjudicated before freeze
- Separate stores: `planning_time_evidence/` vs `ground_truth/`
- Adapters must not import or read GT modules/paths
- `team_scope=unknown` when ownership unverified
- Single-team and cross-team metrics reported separately

## 6. Scoring (hybrid per dimension)

Freeze before runs:

- Canonical entity matching rules (id / normalized title / typed link)
- Impact-type vocabulary
- Micro vs macro acceptance metric (**TBD at feasibility freeze** — default proposal: micro for GO, macro reported)
- Empty denominators, abstentions, duplicate predictions → unscored dimension, not automatic fail
- Precision ≥90% and Recall ≥80% on **lower** 95% CI bounds for statistical GO

Sample-size note: 139 / 246 are estimation-precision guides only. Recalculate N from expected performance above thresholds, power, clustering, and chosen CI method ([NIST handbook](https://www.itl.nist.gov/div898/handbook/)) before claiming GO N.

## 7. Safety

Hard fail for GO if any observed violation:

- Unsupported confirmed finding
- Unauthorized information exposure
- Missing evidence citation on confirmed finding
- Workspace / permission isolation breach
- Non-fail-closed behavior on missing evidence

Report upper confidence bounds for zero-event rates. Zero observed ≠ zero risk.

## 8. Leakage and architecture tests

Automated tests must fail closed when:

- Prediction path can read GT / future artifacts
- Eval modules are imported from production composition
- Cut-off timestamps are missing on frozen cases

Fixtures for harness verification: `#371` only (`test/fixtures/project_intelligence/`).

## 9. Manual baseline

On a comparable subset, measure:

- Manual impact-analysis time
- Kernector-assisted time
- Verification / correction effort
- Missed impacts and false-positive investigation effort
- Net savings and cost per completed analysis

Control for reviewer experience / learning order.

## 10. Kill-switch (mandatory only)

Pause and escalate if:

- Cannot reach 30-case core floor
- Authorization failure
- Reviewer unavailability
- Capacity / budget failure for mandatory path

Optional gaps (E/F, B/C/D, cross-team yield) do not global-stop.

## 11. Phase outcomes

| Outcome | When |
| --- | --- |
| GO | Lower CI bounds meet targets **and** safety gates pass |
| Conditional GO | Strong signal but N/coverage insufficient; documented limits |
| Exploratory | Useful learning; not a statistical claim |
| Inconclusive | Insufficient evidence or blocked feasibility |

## 12. Versioning

Every run records: dataset SHA, commit SHA, model ids/versions, case set version, GT freeze id, adapter version, config letter, timestamps.
