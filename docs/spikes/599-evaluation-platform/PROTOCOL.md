# Shared PoC protocol — evaluation platform (#599)

**Status:** Structure/BM25/routing freeze only — **not** cleared for independent LLM correctness claims.  
**Dataset version:** `kernector.spike599.v1`  
**Main SHA (branch point):** `a60e88739a4f0fb640e5cefe629db4a65930a732`  
**Baseline SHA:** recorded in the #599 freeze comment (this file cannot contain its own freeze commit).  
**Parent branch:** `spike/599-evaluation-platform`  
**PoC branches:** `spike/680-evaluate-langfuse` (#680), `spike/evaluate-langsmith` (#681) — both from the **same baseline SHA**.  
**Independent validation evidence:** `docs/spikes/599-evaluation-platform/evidence/dataset_validation_2026-12-11.json` (re-run via `uv run python -m spikes.shared_599.validate_datasets`).

### Gate before treating #680 / #681 as evaluation of Kernector quality

Vendor PoCs may exercise **platform plumbing** (datasets, scores, traces) against these fixtures. They must **not** claim validated RAG answers, Judge reliability, or live Test Design until all gates are true:

| Gate | Meaning | Status (2026-12-11) |
| --- | --- | --- |
| Deterministic routing | `classify_turn` matches `gold_routing.json` | Pass |
| BM25 smoke / repro | Offline retrieval covers expected sources; repro matches frozen hits | Pass |
| Corpus grounding | Reference claims appear in corpus texts | Pass |
| Independent LLM answers | Live ask path; answers ≠ `reference_answer` copies | **Fail** (offline capture only) |
| Judge reliability | Live EvaluateRag 3×90 per PROTOCOL | **Fail** (not run) |
| Live Test Design | Suggest/Generate vs synthetic contract | **Fail** (synthetic only) |

`ready_for_vendor_poc_compare` remains **false** until the three Fail rows are closed.

## Mandatory requirements (binary, fail-closed)

1. Works without LangChain and LangGraph.
2. Needs no vendor SDK in the domain or application layers.
3. Preserves workspace isolation and RBAC.
4. Can be used without exposing credentials or unauthorized sensitive workspace data.
5. Licensing supports Kernector commercial distribution and customer deployment.
6. Supports configurable Judge models and multiple LLM providers.
7. Supports reusable evaluation across domain packs.
8. Datasets, criteria, Judge prompts, and scoring definitions remain Kernector-owned or portable.
9. Platform can be replaced without redesigning the core architecture.
10. Supports reproducible evaluation with measurable results.

**Self-hosted Adopt rule (recommendation cap, not an 11th mandatory):** Self-hosted is **mandatory for “Adopt”**. Cloud-only maximum is **Adopt with Conditions**.

## Decision matrix weights (frozen)

| Dimension | Weight |
| --- | --- |
| LLM-as-a-Judge capabilities | 25% |
| Evaluation and custom evaluators | 25% |
| Datasets and regression testing | 20% |
| Experiments and model comparison | 10% |
| Integration and maintainability | 10% |
| Cost and commercial licensing | 5% |
| Production monitoring and observability | 5% |

**Scoring:** Each of 15 criteria scored 0–5. Scale: 0 = missing, 1 = vendor claim only, 3 = verified with workarounds, 5 = verified without workarounds. Official terms/prices with source+date count as verified. Dimension score = mean of mapped criteria. Final = Σ(weight × score/5). Unverified ≠ supported. Adequate bar: each criterion and dimension ≥ 3.0/5. Failing any mandatory requirement rules the platform out regardless of score.

### Criterion → dimension map

| # | Criterion | Dimension |
| --- | --- | --- |
| 1 | Integration with Kernector | Integration |
| 2 | Framework independence | Integration |
| 3 | Provider-agnostic interfaces | Integration |
| 4 | Judge and custom evaluators | Judge; Evaluators |
| 5 | RAG evaluation | Evaluators |
| 6 | Online and offline | Experiments |
| 7 | Datasets and experiments | Datasets; Experiments |
| 8 | Portal and reporting | Monitoring |
| 9 | API and SDK | Integration |
| 10 | Human feedback | Evaluators |
| 11 | Isolation and security | Pass/fail (mandatory 3–4); unweighted score |
| 12 | Deployment | Integration |
| 13 | Licensing | Cost/licensing |
| 14 | Cost | Cost/licensing |
| 15 | Complexity, overhead, lock-in | Integration |

## Models and prompts

Record exact System AI Settings IDs **before any live call** (operator step):

| Role | Source | Recorded ID |
| --- | --- | --- |
| Answer (`chat`) | System AI Settings | _operator fills before live capture_ |
| Judge | System AI Settings (`judge` purpose) | _operator fills before live capture_ |
| Embedding | System AI Settings / runtime | _operator fills before live capture_ |
| Rewrite | System AI Settings / runtime | _operator fills before live capture_ |

**Prompt versions:**

- RAG Judge: `kernector.rag-judge.prompts.v1` (file hash recorded at freeze in `data/eval/spikes/599/hashes.json`)
- Test Design suggest: `packs/software_delivery/test_design/prompts/suggest_tests.md` (hash in `hashes.json`)
- Test Design generate: `packs/software_delivery/test_design/prompts/` generate prompt (hash in `hashes.json`)

**Offline / no-key mode:** Workload A answers may be frozen from `reference_answer` + BM25 contexts via `spikes/shared_599/capture.py --mode offline`. Both PoCs must use the same `data/eval/spikes/599/outputs/` files.

## Workloads

### A — RAG Judge

- Dataset: `data/eval/cases.json` + `data/eval/corpus.json` (6 `kind=ask` cases)
- Metrics: `context_relevance`, `faithfulness`, `answer_correctness`, `citation_accuracy`, `citation_completeness`
- Scorer: Kernector Judge (`EvaluateRag`); platforms **record** scores
- Gold: `data/eval/spikes/599/gold_rag.json` (`draft_pending_live_capture` — not Judge-validated)

### B — Test Design (code scorers only)

- Synthetic evidence: `data/eval/spikes/599/test_design_evidence.json`
- Frozen draft/cases output: `data/eval/spikes/599/outputs/workload_b.json`
- Scorers: coverage recall/precision vs gold + required-field checks (no Test Design Judge; rubric stays #341)
- Gold: `data/eval/spikes/599/gold_test_design.json` (`approved_synthetic_contract` only)

### C — Turn routing (no model calls)

- Queries: `data/eval/spikes/599/routing_cases.json`
- Scorer: exact-match `RoutingKind` (+ reason where specified)
- Gold: `data/eval/spikes/599/gold_routing.json` (`validated_deterministic`, re-checked 2026-12-11)

## Judge reliability

Run live Judge **3×** on captured Workload A answers (90 calls). Reuse those scores for Cloud and self-hosted exports.

- **Consistency:** max−min ≤ 0.10 in ≥ 90% of the 30 case-metric pairs
- **Agreement:** mean Judge within 0.20 of human gold in ≥ 80% of pairs
- Judge failures count as misses; report separately

When live Judge credentials are unavailable, mark reliability **unverified** and still run offline platform experiments on frozen outputs.

## Cost methodology

- Prefer free-tier / self-hosted first; document paid-feature walls
- Measure tokens for the frozen workloads when live Judge runs
- **Representative commercial workload (estimate only):** 1 000 RAG ask evaluations/day × 5 metrics × 30 days; 100 Test Design drafts/day; 10 000 routing decisions/day (routing is free of LLM cost)
- **Spend cap for disposable Langfuse-native Judge key (self-hosted only):** USD $5; requires explicit operator approval before use
- Record prices with source URL and verification date

## Migration / replaceability checklist

- Kernector-owned datasets and gold remain in-repo
- Adapter behind infrastructure/spike boundary; swap recorder without changing runners
- Export runs/scores via API/SDK
- Document lock-in: proprietary score schemas, prompt hosting, dataset formats

## Isolation for spike runs

```bash
export LANGSMITH_TRACING=false
export LANGCHAIN_TRACING_V2=false
```

Never commit secrets. Credentials and Langfuse project creation are manual operator steps.

## #681 coordination

1. Branch `spike/evaluate-langsmith` from the **same baseline SHA** as #680.
2. Keep LangSmith dependencies in an isolated uv project (do not rewrite root `uv.lock`).
3. Open PR into `spike/599-evaluation-platform` only — never `main`.
4. Use identical `data/eval/spikes/599/` inputs, gold, and thresholds.

## Protocol change control

Any change after freeze requires explicit approval and rerun of affected experiments before comparing #680 vs #681.
