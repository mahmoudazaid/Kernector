# #734 evaluation artifacts

Reusable evaluation foundation for planning-time change impact.

| Path | Role |
| --- | --- |
| `contracts/` | Case / evidence / GT / scoring / freeze / report / predictions schemas and loaders |
| `cases/` | Eligible case definitions (prediction inputs only) |
| `planning_time_evidence/` | Cut-off-bounded evidence packs |
| `ground_truth/` | Dual-reviewed GT (adapters must not read) |
| `runs/` | Versioned Config A (and optional) run records |
| `scripts/` | Inventory / eligibility / integrity helpers |

Shared dataset: [`../../datasets/shopnova/v1/`](../../datasets/shopnova/v1/).

Docs: [`../../../../docs/spikes/734-planning-time-change-impact/`](../../../../docs/spikes/734-planning-time-change-impact/).

## ADR compliance (skip new ADR)

No new ADR for this harness slice (ADR 0017 §1: no new production ports/layers/extension patterns). Governing ADRs:

| ADR | Role |
| --- | --- |
| [0017](../../../../docs/adr/0017-architecture-governance-and-extension-standards.md) | Skip new ADR; keep eval out of production trees |
| [0011](../../../../docs/adr/0011-project-intelligence-foundation.md) | Config A uses assemble / project intelligence |
| [0001](../../../../docs/adr/0001-domain-agnostic-knowledge-foundation.md) | No domain vocabulary in core |
| [0006](../../../../docs/adr/0006-workspace-scope-identity.md) / [0014](../../../../docs/adr/0014-trusted-workspace-context.md) / [0015](../../../../docs/adr/0015-workspace-scoped-vector-lexical.md) / [0016](../../../../docs/adr/0016-permission-catalog-and-rbac.md) | Workspace isolation for seeded eval runs |

Config A product orchestration lives under `docs/spikes/734-planning-time-change-impact/poc/` and wraps existing `build_ask_knowledge` / assemble / relationships factories only.

## Authorization gates

1. **ShopNova metadata inspection** — required before processing all 589 tickets for eligibility.
2. **ShopNova evaluation / index seed** — required before Config A runs against ShopNova content.
