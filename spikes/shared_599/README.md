# Shared #599 helpers (vendor-neutral)

**Status:** Pending Manual Dataset Rebuild — scripts still reference deleted
`data/eval/spikes/599/` paths and will fail until those fixtures are recreated
and approved file-by-file.

```bash
# Do not run until operators approve rebuilt inputs:
uv run python -m spikes.shared_599.validate_datasets
uv run python -m spikes.shared_599.capture --mode offline
```

`validate_datasets` previously wrote evidence under
`docs/spikes/599-evaluation-platform/evidence/` (removed with the reset).

Live capture still requires System AI chat credentials and PROTOCOL model IDs.
