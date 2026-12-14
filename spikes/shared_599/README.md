# Shared #599 helpers (vendor-neutral)

| Asset | Location |
| --- | --- |
| Frozen inputs + protocol | `data/eval/spikes/599/` |
| Spike index / PoC reports | `docs/spikes/599-evaluation-platform/` |
| Evidence dumps from these tools | `docs/spikes/599-evaluation-platform/evidence/` |

```bash
export LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
# Only after operators approve rebuilt inputs:
uv run python -m spikes.shared_599.validate_datasets
uv run python -m spikes.shared_599.capture --mode offline
```

Live capture still requires System AI chat credentials and PROTOCOL model IDs.
Judge implementation itself is unchanged (see #484 / #482 under Epic #74).
