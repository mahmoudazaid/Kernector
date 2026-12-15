# Feasibility and cost worksheet (#734)

Do **not** fabricate numbers. Fill via the stated measurement method. Unresolved TBD ≠ approved budget.

Owner must sign the feasibility checkpoint before substantial Config A runs.

## Mandatory vs optional

| Bucket | Includes |
| --- | --- |
| Mandatory | ShopNova migration, harness TDD, ≥30 core GT, Config A, safety, manual baseline, Phase 1 report, merge |
| Optional | Config F (competitor), waiting on `#608` B/C, Config D, Config E (oasdiff + AI hybrid), Config G live run |

## Worksheet

| Area | Value | Unit | Evidence / method | Assumptions | Uncertainty | Owner / reviewer |
| --- | --- | --- | --- | --- | --- | --- |
| Candidate pool size | 589 | tickets | `len(corpus.json)` post-migration | Corpus equals candidate universe | Low | Auto |
| Raw type mix | test 303 / user_story 131 / bug 55 / task 44 / technical_story 38 / epic 12 / other 6 | tickets | `inventory_candidates.py` 2026-12-14 | Not eligibility | Low | Auto |
| Heuristic: description/content | 507 | tickets | inventory | Not GT | Low | Auto |
| Heuristic: relationships | 508 | tickets | inventory | Link quality unreviewed | Med | Auto |
| Heuristic: test signal | 304 | tickets | inventory | Includes source_type=test | Med | Auto |
| Qualification yield (core) | TBD | % or count | Human eligibility rubric on inventory + planning-time snapshot recoverability | ≥30 floor required | High until dual-review sample | |
| Dual-review hours | TBD | person-hours | Pilot timing on 3–5 cases × projected N × 2 reviewers | Learning curve declines after pilot | Med | |
| Engineering person-days | TBD | days | Breakdown: migrate, harness, adapters, report, tests | No top-level `spikes/` package | Med | |
| Sprint 08 capacity | TBD | hours | Owner-stated available hours | Milestone fixed | — | Owner |
| Infra / LLM cost | TBD | EUR | Token meter on pilot Config A × N | Model prices stable | Med | |
| Reviewer rate | TBD | EUR/h | Owner-approved rate | — | — | Owner |
| Total EUR (mandatory) | TBD | EUR | Capacity × hours + infra | — | High until filled | |
| Expected effective N after clustering | TBD | cases | PROTOCOL sample-size calc | Clustering unknown pre-inventory | High | |
| GO N (statistical) | TBD | cases | Expected P/R above thresholds + power + CI method | Not 139/246 by fiat | High | |

## Kill-switch triggers (mandatory)

- [ ] Core floor &lt; 30 after inventory
- [ ] Dataset authorization denied
- [ ] Hash drift not reapproved when freeze requires it
- [ ] Reviewers unavailable
- [ ] Capacity / EUR insufficient for mandatory path

## Checkpoint sign-off

| Item | Status |
| --- | --- |
| Inventory complete | Pending |
| Reviewers named (2) | Pending |
| Mandatory budget filled | Pending |
| Owner sign-off | Pending |
| Date | |

## Measurement log

| Date | Action | Result |
| --- | --- | --- |
| 2026-12-14 | Migrated ShopNova from pin; verified observed SHA | `216d60511d5a…`; status remains drift awaiting reapproval |
