# Planning-time change impact spike (#734)

Human-facing execution index. Methodology lives in [PROTOCOL.md](PROTOCOL.md). Restored GitHub issue draft (owner approval required before update): [ISSUE_BODY_RESTORED.md](ISSUE_BODY_RESTORED.md).

| Role | Location |
| --- | --- |
| Protocol / methodology | [PROTOCOL.md](PROTOCOL.md) |
| Feasibility / cost worksheet | [estimates.md](estimates.md) |
| Shared ShopNova dataset | [`data/eval/datasets/shopnova/v1/`](../../../data/eval/datasets/shopnova/v1/) |
| Harness, cases, GT, runs | `data/eval/spikes/734/` |
| Config A / optional adapters | [`poc/`](poc/) |
| Tests | `test/spikes/734_planning_time_change_impact/` |
| Restored issue body draft | [ISSUE_BODY_RESTORED.md](ISSUE_BODY_RESTORED.md) |

## Status

| Gate | Status |
| --- | --- |
| Plan approved | Yes |
| Restored issue body owner-approved | **Pending** — do not update GitHub until approved |
| ShopNova migration | In progress — hash drift awaiting owner reapproval |
| Feasibility checkpoint | Pending inventory |
| GT freeze | Not started |
| Config A run | Not started |
| Phase 1 merge | Not started |

## Phase 1 DoD (summary)

1. ≥30 dual-reviewed core cases frozen with leakage controls
2. Reusable foundation under `data/eval/spikes/734/` mergeable to `main`
3. Config A executed via real Kernector capabilities only
4. Metrics + 95% CIs + safety gates + manual baseline reported
5. Decision: GO / Conditional GO / exploratory / Inconclusive
6. Independent of `#608` / `#738` completion

## Verify

```bash
uv run pytest test/spikes/734_planning_time_change_impact/ -q
```
