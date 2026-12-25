# Private evaluation datasets (local only)

Authorized confidential corpora for spike #734 live **outside** committed git history.

## Configure

```bash
export KERNECTOR_EVAL_PRIVATE_DATASET_ROOT=/absolute/path/to/dataset
```

Expected layout (same as ShopNova v1):

- `corpus.json`
- `dataset_meta.json` (must include matching `corpus_sha256`, `corpus_timezone`, `integrity_status`)

Or place a dataset under this directory (gitignored except this README):

```text
data/eval/private/<name>/{corpus.json,dataset_meta.json}
```

## Rules

- Do **not** commit raw tickets, attachments, or PII
- Do **not** transmit corpus bytes without explicit operator authorization
- Processing stays local; reports may include **sanitized fingerprints** only
- Approval gates still apply: `integrity_status` must be `approved` before measured eval (`require_approved_corpus`)
- Private roots skip the **in-repo** pinned ShopNova SHA check but still require corpus↔meta SHA consistency

## Fingerprint

Use `shared.loaders.dataset.dataset_fingerprint()` (or the #734 `contracts.dataset` shim) for reproducible aggregate digests in reports.

Canonical private location after #758: `data/eval/datasets/private/`. This directory remains supported.
