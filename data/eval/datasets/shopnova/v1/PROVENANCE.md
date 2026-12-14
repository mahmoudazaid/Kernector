# ShopNova shared eval dataset — v1

Canonical shared corpus for evaluation spikes that need ShopNova planning/work-item evidence.

| Field | Value |
| --- | --- |
| Dataset id | `kernector.datasets.shopnova.v1` |
| Source spike | [#599](https://github.com/mahmoudazaid/Kernector/issues/599) |
| Source pin commit | `c5e6d090284d21a7636f65bddc915a25a2045076` |
| Migrated for | [#734](https://github.com/mahmoudazaid/Kernector/issues/734) (shared with #599 / #608 / #738) |
| Tickets | 589 |
| Observed corpus SHA-256 | `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195` |
| Prior approved corpus SHA-256 | `5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58` |
| Integrity status | `corpus_hash_drift_awaiting_reapproval` |
| Corpus timezone | `UTC` (owner-confirmed; naive timestamps in `corpus.json`) |

## Included assets

- `corpus.json` — work-item corpus (no #599 gold labels)
- `attachments/` — referenced attachment binaries
- `attachment_manifest.json` — integrity + coverage counts (status preserved from pin)
- `domain_glossary.json` — domain terms
- `shopnova_users.json` — user mapping

## Explicit exclusions

Do **not** treat as shared ground truth or reusable predictors:

- `#599` gold labels (`rag_gold_labels.json`, `test_design_gold_labels.json`)
- Judge prompts, calibration cases, vendor decision matrices
- Spike-specific eval results or rubrics from `#599`

## Authorization and reapproval

1. Owner must explicitly reapprove the observed corpus SHA-256 before any freeze that depends on this dataset.
2. Owner must confirm ShopNova usage authorization for offline evaluation.
3. Until reapproval, consumers must record `integrity_status=corpus_hash_drift_awaiting_reapproval` on runs and must not claim a frozen approved corpus.

## Verification

```bash
python3 - <<'PY'
import hashlib, json, pathlib
p = pathlib.Path("data/eval/datasets/shopnova/v1/corpus.json")
print(hashlib.sha256(p.read_bytes()).hexdigest())
print(len(json.loads(p.read_text())))
PY
```

Expected SHA-256: `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195`
