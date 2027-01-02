# Private evaluation datasets (local only)

Authorized confidential corpora live **outside** committed git history.

This directory is the canonical private-dataset location after #758.
`data/eval/private/` remains supported for existing #734 docs and env workflows.

## Configure

```bash
export KERNECTOR_EVAL_PRIVATE_DATASET_ROOT=/absolute/path/to/dataset
```

Or place a dataset under this directory (gitignored except this README):

```text
data/eval/datasets/private/<name>/{corpus.json,dataset_meta.json}
```

## Rules

- Do **not** commit raw tickets, attachments, credentials, source archives, or PII
- ShopNova and ERPNext source zips live under `shopnova/source_snapshots/` and
  `erpnext/source_snapshots/`; commit only sanitized manifests
- Do **not** transmit corpus bytes without explicit operator authorization
- Processing stays local; reports may include **sanitized fingerprints** only
- Approval gates still apply: `integrity_status` must be `approved` before measured eval

## Fingerprint

Use `shared.loaders.dataset.dataset_fingerprint()` after adding `data/eval` to `sys.path`.
