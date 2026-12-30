# #734 Feasibility checkpoint (in progress)

**Date:** 2026-12-14  
**Branch:** `feat/734-planning-time-change-impact`  
**Corpus pin:** `c5e6d090284d21a7636f65bddc915a25a2045076`

## Done

| Check | Result |
| --- | --- |
| ShopNova migrated to `data/eval/datasets/shopnova/v1/` | Yes (589 tickets, 72 attachments) |
| SHA-256 vs pin observation | Matches pin observed hash `216d60511d5a…` |
| vs previously approved hash `5dcef253a29f…` | **Drift** → `corpus_hash_drift_awaiting_reapproval` |
| Inventory script | `data/eval/spikes/734/runs/inventory-2026-12-14.json` |
| Integrity + case + architecture tests | 8 passed |

## Inventory (not eligibility)

| Signal | Count |
| --- | --- |
| Total tickets | 589 |
| test / user_story / bug / task / technical_story / epic / other | 303 / 131 / 55 / 44 / 38 / 12 / 6 |
| Heuristic: description/content | 507 |
| Heuristic: relationships | 508 |
| Heuristic: test signal | 304 |

Heuristics ≠ dual-reviewed core cases. Yield to ≥30 core still **TBD** pending human eligibility rubric + planning-time snapshot recoverability.

## Owner blockers (do not unblock in code)

1. ~~Approve `ISSUE_BODY_RESTORED.md` before any `gh issue edit 734`~~ — **done** (issue body + Config G applied under `#734`)
2. Reapprove corpus hash under drift status
3. Authorize ShopNova dataset use for `#734` eval
4. Assign dual reviewers + capacity for ≥30 core GT

## Next engineering (unblocked)

- Eligibility rubric sample pass toward ≥30 core candidates
- GT / scoring / freeze / leakage contracts (TDD)
- Config A runner wiring to real `AssembleProjectContext` / retrieve (pinned commit)
