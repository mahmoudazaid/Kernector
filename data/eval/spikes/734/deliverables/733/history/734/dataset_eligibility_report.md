# Dataset eligibility report

## eligible_core = 0

- ShopNova integrity_status is corpus_hash_drift_awaiting_reapproval
- Zero tickets expose planning_revision_id / content_hash / evidence_cutoff_at / revision_at
- Dual-review capacity flag is false (no assigned dual reviewers)
- Ground truth freeze not started (cases/ and ground_truth/ empty aside from READMEs)
- PROTOCOL §5 fail-closed: do not fabricate snapshots or GT to force eligibility

## Rejection breakdown (ShopNova v1 projection)

| Reason | Count (tickets affected) |
| --- | ---: |
| `missing_planning_time_evidence` | 268 |
| `missing_historical_snapshots` | 268 |
| `missing_relationships` | 67 |
| `insufficient_ground_truth` | 268 |
| `temporal_leakage_risk_uncontrolled` | 268 |
| `source_type_not_primary_change` | 321 |
| `dual_review_capacity_unavailable` | 589 |
| `corpus_hash_drift_awaiting_reapproval` | 589 |
| `other_eligibility_failures` | 0 |

Notes:
- Primary-change candidates still lack reconstructable planning snapshots → counted under missing snapshot / planning evidence / GT / leakage-control gaps.
- Non-primary source types counted under `source_type_not_primary_change`.
- Dual-review and corpus drift apply corpus-wide.

## Inventory

- Tickets: 589
- Primary candidates: 268
- With relationships: 508
- Planning snapshot fields present: **all zero**

## Private datasets

- Env: `KERNECTOR_EVAL_PRIVATE_DATASET_ROOT`
- Gitignored: `data/eval/private/`, `.kernector-private-datasets/`
- Raw data committed: **false**
- External transmission default: **false**
- Fingerprint only in reports (see JSON twin)

## Synthetic fixture

Structurally eligible when snapshots exist: 2 / dual-review still gates eligible_core to 0.

## Minimum unblock actions

- Owner reapproval of ShopNova corpus hash (clear drift status → approved)
- Capture historical planning revisions (revision_id + content_hash + revision_at ≤ cutoff)
- Assign two distinct dual reviewers and set dual_review_capacity
- Freeze ≥30 dual-reviewed core cases with leakage controls
- Optional: point KERNECTOR_EVAL_PRIVATE_DATASET_ROOT at authorized private corpus with same schema
