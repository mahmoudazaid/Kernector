# Langfuse evaluation PoC (#680)

**Baseline SHA:** `ab1d9f4c43a5860cc86b524b0a45c582bee717ec`  
**Main SHA:** `a60e88739a4f0fb640e5cefe629db4a65930a732`  
**Branch:** `spike/evaluate-langfuse`  
**Protocol:** [PROTOCOL.md](PROTOCOL.md)  
**Legacy audit:** [legacy-audit.md](legacy-audit.md)  
**Evidence date:** 2026-12-10

## Recommendation

**Adopt with Conditions**

Conditions:

1. Self-hosted must be validated in an operator session with real project keys before any **Adopt** recommendation (protocol Adopt rule).
2. Production wiring stays out of scope (#222); adapter remains spike/infrastructure-only.
3. Live Judge reliability (3×90 calls) and Cloud free-tier portal screenshots require operator credentials — marked **unverified** below where not run.
4. Native Langfuse Judge only on self-hosted with disposable spend-capped key.

Offline Kernector-owned workloads A/B/C, architecture guards, LangChain-free runner, and replaceable recorder were **runtime-verified** locally.

## PoC architecture

```text
data/eval/spikes/599/outputs  →  spikes/langfuse_poc/runner.py
                                      │
                                      ├─ scorers (Kernector-owned)
                                      └─ EvaluationRecorder
                                           ├─ InMemoryEvaluationRecorder (tests/offline)
                                           └─ LangfuseEvaluationRecorder (infrastructure/eval/langfuse)
```

- Vendor SDK only under `infrastructure/eval/langfuse/` and `spikes/langfuse_poc/`
- Isolated uv project `spikes/langfuse_poc/` (`langfuse==5.3.0`) — root `uv.lock` untouched
- No `domain/` / `application/` changes; no `composition` import in the runner

## Setup / execution

See [`spikes/langfuse_poc/README.md`](../../../spikes/langfuse_poc/README.md).

```bash
export LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
cd spikes/langfuse_poc && uv sync
PYTHONPATH=../.. uv run pytest -q
PYTHONPATH=../.. uv run python -m spikes.langfuse_poc.runner
```

Credentials: manual operator steps only (`.env.example` placeholders).

## Experimental results (offline frozen inputs)

Source: `docs/spikes/599-evaluation-platform/evidence/offline_run.json`

| Workload | Result |
| --- | --- |
| A — RAG (6 ask cases) | 6 runs recorded; metrics exported from approved gold (no live Judge) |
| B — Test Design | recall/precision/field_rate/coverage = **1.0** |
| C — Turn routing | routing_accuracy = **1.0** |

Tests: `spikes/langfuse_poc` **9 passed**; root architecture (incl. Langfuse allowlist + layer boundaries/grouping) **700 passed** in targeted run.

## Criterion scores (0–5)

Evidence tiers: **V** = runtime-verified in this PoC, **D** = vendor docs / official terms (schema-supported or declared with source), **U** = unverified here.

| # | Criterion | Cloud | Self-hosted | Score | Notes |
| --- | --- | --- | --- | --- | --- |
| 1 | Integration | — | — | 4 | V: adapter + runner on frozen Kernector fixtures |
| 2 | Framework independence | — | — | 5 | V: langchain-free test; no composition import |
| 3 | Provider-agnostic interfaces | — | — | 5 | V: swap InMemory vs Langfuse recorder |
| 4 | Judge / custom evaluators | U | U/D | 3 | V: custom scorers B/C; A records Judge-shaped metrics offline; live Judge reliability U; native LF Judge self-hosted-only per protocol |
| 5 | RAG evaluation | U | U | 3 | V: five metrics exported offline; live agreement U |
| 6 | Online / offline | U | U | 3 | V: offline experiment reproducible; online live trace U without keys |
| 7 | Datasets / experiments | U | U | 3 | V: `ensure_dataset` + fake client; live version/regression U |
| 8 | Portal / reporting | U | U | 2 | D: Cloud/self-hosted UI exist; screenshots pending operator login |
| 9 | API / SDK | 4 | 4 | 4 | V: SDK adapter unit-tested with fake; live read-back U |
| 10 | Human feedback | U | U | 2 | D: annotation/export documented by vendor; not exercised |
| 11 | Isolation / security | U | U | 3 | Mandatory 3–4: design uses separate projects/keys; dual-project probe U |
| 12 | Deployment | U | 3 | 3 | Compose provided (Langfuse **v4** web/worker + Postgres + ClickHouse + Redis + MinIO, UI `:3100`). First naive `langfuse:3` single-container attempt failed (`CLICKHOUSE_URL` required). Self-hosted is heavier than Cloud; clean authenticated start still operator-gated |
| 13 | Licensing | 4 | 4 | 4 | D: MIT for OSS self-host; Cloud ToS — verify at https://langfuse.com (date 2026-12-10); commercial distribution still legal-review |
| 14 | Cost | 3 | 3 | 3 | D: free tier + self-host infra; commercial workload estimate in PROTOCOL; measured tokens U |
| 15 | Complexity / lock-in | — | — | 4 | V: small adapter (~LOC in spike); export via SDK; migration checklist in PROTOCOL |

### Dimension roll-up (approx.)

| Dimension | Weight | Score /5 |
| --- | --- | --- |
| Judge | 25% | 3.0 |
| Evaluators | 25% | 3.0 |
| Datasets | 20% | 3.0 |
| Experiments | 10% | 3.0 |
| Integration | 10% | 4.4 |
| Cost/licensing | 5% | 3.5 |
| Monitoring | 5% | 2.0 |
| **Weighted total** | 100% | **≈ 3.16** |

Mandatory requirements 1–2, 8–10: **pass** on offline evidence. 3–7, 5 (licensing commercial): **conditional / needs operator+legal confirmation**.

## Security / isolation

- No secrets committed; `.env.example` placeholders only
- Spike runs force `LANGSMITH_TRACING=false` / `LANGCHAIN_TRACING_V2=false`
- Synthetic / public eval data only

## Lock-in / migration

Recorder Protocol allows replacing Langfuse with another backend without changing scorers or frozen fixtures. Datasets and gold remain in `data/eval/spikes/599/`.

## Deviations from protocol

1. Live Judge reliability (3×) **not run** — no OpenRouter / System AI Settings keys in the agent environment.
2. Cloud free-tier and authenticated self-hosted portal screenshots **not captured** — no Langfuse project keys; Docker image pull may still be in progress at report time.
3. Offline Workload A answers are `reference_answer` + BM25 contexts (PROTOCOL offline mode), not live RAG answers.

## Links

- Code: `infrastructure/eval/langfuse/`, `spikes/langfuse_poc/`
- Tests: `spikes/langfuse_poc/tests/`, `test/architecture/test_langfuse_spike_imports.py`
- Evidence: `docs/spikes/599-evaluation-platform/evidence/offline_run.json`
- Screenshots dir: `docs/screenshots/599-langfuse/` (placeholders until operator session)
