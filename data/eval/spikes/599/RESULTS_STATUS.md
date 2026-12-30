# #599 evaluation results — provenance status

## Policy

- Historical evidence under `docs/spikes/599-evaluation-platform/evidence/` is
  retained; do not delete run dumps to “fix” corpus migration.
- Any result that claimed a frozen **approved** ShopNova corpus is **stale**
  while shared dataset integrity is
  `corpus_hash_drift_awaiting_reapproval`.
- Results that record only the **observed** corpus SHA-256
  `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195` remain
  hash-consistent with `data/eval/datasets/shopnova/v1/corpus.json`, but are
  still not freeze-eligible until owner reapproval.
- Spike-local copies of `corpus.json` / `attachments/` under
  `data/eval/spikes/599/` were removed after byte-identical verification
  against the shared dataset; new runs must resolve sources via
  `dataset_ref.json` → `data/eval/datasets/shopnova/v1/` and
  `data/eval/shared/loaders/dataset.py`.
- Draft review packages under `data/eval/benchmarks/{rag/shopnova_599,test_design,judge_calibration}/`
  copy spike cases and gold for human review. They do not replace the
  spike-owned Draft copies and they are not freeze-eligible.

## Current inventory

| Artifact | Status |
| --- | --- |
| Frozen vendor PoC run records | None checked in on this branch |
| Evidence dumps | Directory present; no hashed run ledger yet |
| Shared corpus | Observed SHA pinned; approved SHA drifted |

## Blockers (owner)

1. Reapprove observed corpus SHA-256 (or restore approved bytes) before freeze.
2. Confirm ShopNova offline-evaluation authorization.
