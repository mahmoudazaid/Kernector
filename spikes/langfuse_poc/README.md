# Langfuse PoC (#680)

Isolated uv project. **Do not** add `langfuse` to the repo root `pyproject.toml` / `uv.lock`.

## Setup

```bash
cd spikes/langfuse_poc
uv sync
cp .env.example .env   # fill keys manually
```

## Operator steps (credentials)

### Cloud free tier

1. Create a Langfuse Cloud project (free tier).
2. Copy public/secret keys into `.env` (never commit).
3. Set `LANGFUSE_HOST=https://cloud.langfuse.com`.

### Self-hosted

```bash
docker compose -p kernector-langfuse-poc up -d
```

1. Open http://localhost:3100 and create a local project/user.
2. Copy keys into `.env` with `LANGFUSE_HOST=http://localhost:3100`.
3. Prefer ≥4 cores / 16 GiB RAM / 100 GiB disk for the host.

Langfuse-native Judge (vendor LLM key stored in Langfuse): **self-hosted only**, disposable spend-capped key (protocol: USD $5), explicit operator approval required.

## Run workloads (offline frozen inputs)

```bash
export LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
cd spikes/langfuse_poc
PYTHONPATH=../.. uv run python -m spikes.langfuse_poc.runner
```

Without Langfuse keys the runner uses an in-memory recorder (still exercises scorers).

## Tests

```bash
cd spikes/langfuse_poc
PYTHONPATH=../.. uv run pytest -q
```

Root architecture guard:

```bash
# from repo root
uv run pytest test/architecture/test_langfuse_spike_imports.py test/architecture/test_layer_boundaries.py -q
```
