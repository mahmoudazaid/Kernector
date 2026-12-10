# Shared #599 capture helpers

Run with ``PYTHONPATH=.`` from the repo root (or ``uv run`` from repo root).

```bash
export LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
uv run python -m spikes.shared_599.validate_datasets
uv run python -m spikes.shared_599.capture --mode offline
```

``validate_datasets`` writes evidence under ``docs/spikes/599-evaluation-platform/evidence/``.
Live ask capture (``--mode live``) still requires System AI Settings IDs recorded in PROTOCOL.
