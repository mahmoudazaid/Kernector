# ADR 0022: Code-usage evidence port (for #731)

## Status

**Proposed** — drafted from spike [#608](https://github.com/mahmoudazaid/Kernector/issues/608).
**Not Accepted.** Owner approval required before [#731](https://github.com/mahmoudazaid/Kernector/issues/731)
implementation. Do not treat this draft as permission to land a production adapter.

Numbering: [ADR 0020](0020-citation-navigation.md) is Accepted on `main`.
[#735](https://github.com/mahmoudazaid/Kernector/issues/735) / PR #740 claims **0021**.
This decision uses **0022**.

## Context

Kernector needs a **code-usage evidence** capability for planning-time change
impact: given a planning-time story / API requirement and pre-change snapshots,
return consumer files/tests that likely need updates, with citations.

Existing baseline: deterministic relationship matchers under
[#375](https://github.com/mahmoudazaid/Kernector/issues/375) /
[#729](https://github.com/mahmoudazaid/Kernector/issues/729)
(`software_delivery.matchers.v1`, [ADR 0011](0011-project-intelligence-foundation.md)).

Spike [#608](https://github.com/mahmoudazaid/Kernector/issues/608) evaluated
OSS Graphify CLI (Access C; package `graphifyy`, Apache-2.0). The first tip-clone
measurement pass is **invalidated** (wrong consumer SHAs, FO mislabeled as M375,
GT not dual-reviewed, corpus PROTOCOL §3 gaps). Current spike outcome is
**INCONCLUSIVE** pending re-freeze + remeasure at `consumer_pre_sha`
(see `docs/spikes/608-graphify-evaluation/deliverables/`). Hosted Graphify /
Jira DC permissions and write-back remain **unverified** (unknown → no).
Sourcegraph is **blocked** until a real search is implemented (binary presence
≠ measured). No baseline result is currently valid: filename-overlap (**FO**) is
only a proxy, and the **#375 matchers were not measured**.

This ADR locks the **port shape and supplier policy** for #731. It does **not**
decide [#734](https://github.com/mahmoudazaid/Kernector/issues/734) product-level
Config A–G/F GO/NO-GO.

Governing constraints:

- Domain-agnostic core ([ADR 0001](0001-domain-agnostic-knowledge-foundation.md))
- Project intelligence relationships ([ADR 0011](0011-project-intelligence-foundation.md))
- Trusted workspace / scope ([ADR 0014](0014-trusted-workspace-context.md),
  [ADR 0006](0006-workspace-scope-identity.md))
- Citation navigation vocabulary ([ADR 0020](0020-citation-navigation.md))
- Extension governance / evidence tiers ([ADR 0017](0017-architecture-governance-and-extension-standards.md)
  §§1, 4.1, 5)
- MCP side effects if a hosted MCP surface is later wired
  ([ADR 0010](0010-mcp-side-effect-tools-shared-registry-hitl.md))

## Decision

### D1. Port ownership

Application defines a provider-agnostic **`CodeUsageEvidencePort`** (name may be
finalized in #731) under application contracts / ports. Composition binds the
sole runtime implementation. Packs and presentation must not import Graphify /
Sourcegraph SDKs.

Domain remains free of Graphify vocabulary ([ADR 0001](0001-domain-agnostic-knowledge-foundation.md)).

### D2. Evidence request / result shape (minimum)

Request (planning-time only):

- Workspace / project trusted context ([ADR 0014](0014-trusted-workspace-context.md))
- Planning story / requirement text
- Producer contract snapshot reference (repo + pre-change SHA)
- Consumer tree reference (repo + pre-change SHA)
- Optional operation/capability ids for matcher assist

Result:

- Ordered candidate paths (files / tests) with confidence or rank
- Per-hit **citation** hooks aligned with [ADR 0020](0020-citation-navigation.md)
  (file + optional range / graph node id when available)
- Explicit abstention when evidence is insufficient
- Evidence tier metadata: `declared` | `schema_supported` | `runtime_verified`
  ([ADR 0017](0017-architecture-governance-and-extension-standards.md) §4.1)

Predictors / adapters **must not** read post-merge diffs, ground truth, or
outcome labels.

### D3. Supplier policy (from #608)

Given the **invalidated** tip-clone pass and current **INCONCLUSIVE** spike state:

| Option | Spike signal | Policy for #731 |
| --- | --- | --- |
| Graphify OSS CLI as **default** sole adapter | Prior tip-clone **G** numbers invalidated; no trusted gate pass | **Do not** adopt as default on current evidence |
| Graphify-assisted | Gate baseline is **G+FO** (filename-overlap proxy); **#375 matchers not measured** | Eligible only after real matcher measurement (or explicit owner approval of FO proxy) clears ≥70% |
| Keep #375/#729 matchers | Not measured in #608 (FO ≠ matchers) | **Retain** as the default production path until a stronger supplier clears a trusted gate |
| Sourcegraph | `blocked` / not measured | Re-evaluate when a real search runs with comparable pins; do not invent scores |

Spike outcome recorded as **INCONCLUSIVE** for “Graphify as default self-hosted
#731 adapter” until corpus re-freeze, dual-reviewed GT, and per-case
`consumer_pre_sha` graphs are remeasured. n=20 remains a spike sample — not
production accuracy proof (#715 gold-set gates remain separate).

### D4. Adapter placement

When an external supplier adapter is approved later:

- Live under `infrastructure/` (or pack-local adapter wired only via composition)
- **Never** under experimental spike trees imported by production
- Architecture tests forbid production → `docs/spikes/608*` / `data/eval/spikes/608*`
  Graphify module imports, including `import graphify` / `graphifyy`
  (pinned by `test/spikes/608_graphify_evaluation/test_608_architecture_boundary.py`)
- Secrets only via env / secret store; never in tracked eval artifacts
- Public-repo-only probes for untrusted hosted uploads unless explicitly authorized

### D5. Capability claims

Self-hosting, Jira DC permissions, and write-back are **hosted** concerns.
CLI runtime must not be used to claim hosted yes. Unknown → no.

## Consequences

### Positive

- #731 has a Proposed ADR to approve before coding (ADR 0017 §1)
- Supplier choice is evidence-backed and separable from #734 product decision
- Leakage and citation constraints are explicit

### Negative / follow-ups

- Graphify is not cleared as default adapter; further measurement or Sourcegraph
  evaluation may be required
- Port implementation, OpenAPI exposure, and pack wiring are **out of scope**
  until this ADR is Accepted
- Re-check free ADR number at acceptance time if 0022 is claimed elsewhere

## References

- Spike protocol: `docs/spikes/608-graphify-evaluation/PROTOCOL.md`
- Decision artifact: `docs/spikes/608-graphify-evaluation/deliverables/decision.md`
- Recall report: `docs/spikes/608-graphify-evaluation/deliverables/recall_report.json`
- #734 readiness handoff: `docs/spikes/608-graphify-evaluation/deliverables/handoff_734/`
  (Config B/C readiness only — not product GO/NO-GO)
