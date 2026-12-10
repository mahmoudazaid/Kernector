# Shared PoC protocol — evaluation platform (#599)

**Status:** Pending Manual Dataset Rebuild  
**Dataset version:** _unset — previous `kernector.spike599.v1` fixtures removed_  
**Main SHA (branch point):** `a60e88739a4f0fb640e5cefe629db4a65930a732`  
**Baseline SHA:** _invalidated — awaiting new freeze after manual rebuild_  
**Parent branch:** `spike/599-evaluation-platform`  
**PoC branches:** `spike/680-evaluate-langfuse` (#680), `spike/evaluate-langsmith` (#681)  
**Prerequisite gate:** `ready_for_vendor_poc_compare` = **false** (blocked until new shared datasets and this protocol are explicitly approved)

### Reset note (manual rebuild)

All files under `data/eval/spikes/599/` (datasets, gold, mappings, hashes, outputs)
and prior validation evidence under `docs/spikes/599-evaluation-platform/evidence/`
were deleted for a controlled, file-by-file rebuild. Previous approvals, gold
statuses (`approved`, `validated_deterministic`, `approved_synthetic_contract`,
`draft_pending_live_capture`), freeze claims, and independent-validation reports
are **invalid**. Restore the pre-reset tree only via Git history / tag
`spike/599-datasets-pre-manual-rebuild` (commit `b5731a337f72066a3ca3d40ac8a0215e5eac8621`).

#680 and #681 remain blocked from comparative evaluation until operators approve
the rebuilt fixtures and re-freeze this protocol. Do not treat vendor PoC runs as
Kernector quality evidence while this status stands.

### Gate before treating #680 / #681 as evaluation of Kernector quality

| Gate | Meaning | Status |
| --- | --- | --- |
| Shared fixtures present | Manually rebuilt and reviewed `data/eval/spikes/599/` | **Pending** |
| Protocol freeze | Baseline SHA + dataset version recorded after approval | **Pending** |
| Deterministic routing | `classify_turn` matches approved routing gold | **Pending** |
| Retrieval smoke / repro | Offline retrieval covers expected sources; hits reproducible | **Pending** |
| Corpus grounding | Reference claims appear in approved corpus texts | **Pending** |
| Independent LLM answers | Live ask path; answers ≠ reference copies | **Pending** |
| Judge reliability | Live EvaluateRag 3×90 per this protocol | **Pending** |
| Live Test Design | Suggest/Generate vs approved evidence contract | **Pending** |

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

**Prompt versions (paths remain; hashes re-recorded after rebuild):**

- RAG Judge: `kernector.rag-judge.prompts.v1`
- Test Design suggest: `packs/software_delivery/test_design/prompts/suggest_tests.md`
- Test Design generate: `packs/software_delivery/test_design/prompts/` generate prompt

**Offline / no-key mode:** After fixtures exist, Workload A answers may be frozen via `spikes/shared_599/capture.py --mode offline`. Both PoCs must use identical approved `data/eval/spikes/599/outputs/` files. Do not run capture until operators approve the input datasets.

## Workloads (objectives — fixture paths TBD)

Paths below are the **intended** layout after manual rebuild. None of these spike files exist until explicitly approved and created.

### A — RAG Judge

- Shared product eval inputs (preserved): `data/eval/cases.json` + `data/eval/corpus.json`
- Spike corpus / maps / gold: under `data/eval/spikes/599/` _(pending)_
- Metrics: `context_relevance`, `faithfulness`, `answer_correctness`, `citation_accuracy`, `citation_completeness`
- Scorer: Kernector Judge (`EvaluateRag`); platforms **record** scores

### B — Test Design (code scorers only)

- Evidence + frozen draft/cases + gold under `data/eval/spikes/599/` _(pending)_
- Scorers: coverage recall/precision vs gold + required-field checks (no Test Design Judge; rubric stays #341)

### C — Turn routing (no model calls)

- Queries + gold under `data/eval/spikes/599/` _(pending)_
- Scorer: exact-match `RoutingKind` (+ reason where specified)

## Judge reliability

Run live Judge **3×** on captured Workload A answers (90 calls). Reuse those scores for Cloud and self-hosted exports.

- **Consistency:** max−min ≤ 0.10 in ≥ 90% of the 30 case-metric pairs
- **Agreement:** mean Judge within 0.20 of human gold in ≥ 80% of pairs
- Judge failures count as misses; report separately

When live Judge credentials are unavailable, mark reliability **unverified** and still run offline platform experiments only on **approved** frozen outputs.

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

1. Branch `spike/evaluate-langsmith` from the **same baseline SHA** as #680 (baseline TBA after rebuild freeze).
2. Keep LangSmith dependencies in an isolated uv project (do not rewrite root `uv.lock`).
3. Open PR into `spike/599-evaluation-platform` only — never `main`.
4. Use identical approved `data/eval/spikes/599/` inputs, gold, and thresholds.

## Protocol change control

No comparative #680 vs #681 claims until a new freeze is approved after the manual rebuild. Any later change requires explicit approval and rerun of affected experiments.
