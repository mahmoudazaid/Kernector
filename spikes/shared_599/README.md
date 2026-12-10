# Shared #599 helpers (vendor-neutral)

**Status:** Pending Manual Dataset Rebuild — the entire `data/eval/` tree was
removed. `capture.py` and `validate_datasets.py` still reference those paths and
will fail until datasets are recreated with explicit operator approval.

```bash
# Do not run until operators approve rebuilt inputs:
uv run python -m spikes.shared_599.validate_datasets
uv run python -m spikes.shared_599.capture --mode offline
```

Live capture still requires System AI chat credentials and PROTOCOL model IDs.
Judge implementation itself is unchanged (see #484 / #482 under Epic #74).
