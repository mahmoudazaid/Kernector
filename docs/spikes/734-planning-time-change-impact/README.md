# Planning-time change impact spike (#734)

Human-facing execution index. Methodology lives in [PROTOCOL.md](PROTOCOL.md). Authoritative GitHub issue body: [ISSUE_BODY_RESTORED.md](ISSUE_BODY_RESTORED.md) (applied under `#734`).

| Role | Location |
| --- | --- |
| Protocol / methodology | [PROTOCOL.md](PROTOCOL.md) |
| Feasibility / cost worksheet | [estimates.md](estimates.md) |
| Shared ShopNova dataset | [`data/eval/datasets/shopnova/v1/`](../../../data/eval/datasets/shopnova/v1/) |
| Harness, cases, GT, runs | `data/eval/spikes/734/` |
| Config A / optional adapters | [`poc/`](poc/) |
| Config G external toolchain stub | [`poc/config_g/`](poc/config_g/) |
| Tests | `test/spikes/734_planning_time_change_impact/` |
| Restored issue body (incl. Config G) | [ISSUE_BODY_RESTORED.md](ISSUE_BODY_RESTORED.md) |

## Status

| Gate | Status |
| --- | --- |
| Plan approved | Yes |
| Issue body + Config G extension | Applied under `#734` (no duplicate ticket) |
| Competitive docs research | UNKNOWN **25.4%** (76/299); was 63.9% — target &lt;15% not met without guessing |
| Hands-on F1–F14 | **0** (`blocked_no_access` / documentation_only) |
| ShopNova migration | Hash drift awaiting owner reapproval; **eligible_core=0** |
| Private dataset path | Supported via `KERNECTOR_EVAL_PRIVATE_DATASET_ROOT` (gitignored) |
| GT freeze | Not started |
| Config A–G / F measured runs | Blocked — see [deliverables/execution_blockers.md](deliverables/execution_blockers.md) |
| Decision | **INCONCLUSIVE** — [deliverables/decision.md](deliverables/decision.md) |
| Archived #734 dashboard | [`data/eval/spikes/734/deliverables/733/history/734/competitive_dashboard.html`](../../../data/eval/spikes/734/deliverables/733/history/734/competitive_dashboard.html) |
| Eval historical #734 reports | [`data/eval/spikes/734/deliverables/733/history/734/`](../../../data/eval/spikes/734/deliverables/733/history/734/) |
| Canonical #733 dashboard | [`data/eval/spikes/734/deliverables/733/comparative_dashboard.html`](../../../data/eval/spikes/734/deliverables/733/comparative_dashboard.html) |
| #733 report generator | `uv run python data/eval/spikes/734/scripts/generate_733_report.py` |
| Phase 1 merge | Not started |

Future #733 overlay runs update the same 12-tab dashboard. Preserve `comparative_dashboard.html`. The native-agent competitive extension uses `native_agent_comparative_dashboard.html`.

## Phase 1 DoD (summary)

1. ≥30 dual-reviewed core cases frozen with leakage controls
2. Reusable foundation under `data/eval/spikes/734/` mergeable to `main`
3. Config A executed via real Kernector capabilities only
4. Config G matrix + comparative metrics + fail-closed stub (no fabricated results)
5. Metrics + 95% CIs + safety gates + manual baseline reported (A–G as available)
6. Decision: GO / Conditional GO / exploratory / Inconclusive — no assumed Kernector superiority
7. Independent of `#608` / `#738` completion for foundation merge

## Verify

```bash
uv run pytest test/spikes/734_planning_time_change_impact/ -q
```
