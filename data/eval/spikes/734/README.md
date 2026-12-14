# #734 evaluation artifacts

Reusable evaluation foundation for planning-time change impact.

| Path | Role |
| --- | --- |
| `contracts/` | Case / evidence / GT / scoring / freeze / report schemas and loaders |
| `cases/` | Eligible case definitions (prediction inputs only) |
| `planning_time_evidence/` | Cut-off-bounded evidence packs |
| `ground_truth/` | Dual-reviewed GT (adapters must not read) |
| `runs/` | Versioned Config A (and optional) run records |
| `scripts/` | Inventory / integrity helpers |

Shared dataset: [`../../datasets/shopnova/v1/`](../../datasets/shopnova/v1/).

Docs: [`../../../../docs/spikes/734-planning-time-change-impact/`](../../../../docs/spikes/734-planning-time-change-impact/).
