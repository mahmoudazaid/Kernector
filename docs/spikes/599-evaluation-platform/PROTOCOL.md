# Shared PoC protocol — evaluation platform (#599)

**Status:** Pending Manual Dataset Rebuild  
**Dataset version:** _unset — all prior `data/eval/` content removed_  
**Main SHA (branch point):** `a60e88739a4f0fb640e5cefe629db4a65930a732`  
**Baseline SHA:** _invalidated — awaiting new freeze after manual rebuild_  
**Parent branch:** `spike/599-evaluation-platform`  
**PoC branches:** `spike/680-evaluate-langfuse` (#680), `spike/evaluate-langsmith` (#681)  
**Prerequisite gate:** `ready_for_vendor_poc_compare` = **false** (blocked until new shared evaluation datasets and this protocol are explicitly approved)

### Reset note (clean start)

The entire `data/eval/` tree was deleted for a controlled, from-scratch rebuild:
product corpora, cases, schemas, baselines, human-review notes, Spike #599
fixtures, gold labels, mappings, hashes, generated outputs, and prior validation
evidence. Previous dataset approvals, freeze claims, and evaluation results tied
to those files are **invalid**.

**Recovery**

- Full pre-clean-start tree (product eval still present): tag
  `spike/599-data-eval-pre-clean-start` (commit `f0789d0362302259a2674784ccc71a05d8b41bd4`)
- Earlier spike fixtures (pre first reset): tag
  `spike/599-datasets-pre-manual-rebuild` (commit `b5731a337f72066a3ca3d40ac8a0215e5eac8621`)

Restore example:
`git checkout spike/599-data-eval-pre-clean-start -- data/eval/`

#680 and #681 remain blocked from comparative evaluation until operators approve
rebuilt datasets and re-freeze this protocol. Do not treat vendor PoC runs as
Kernector quality evidence while this status stands.

Judge implementation and evaluation quality are reviewed separately under #484
and #482 within Epic #74 — those code paths were not modified by this reset.

### Gate before treating #680 / #681 as evaluation of Kernector quality

| Gate | Meaning | Status |
| --- | --- | --- |
| Shared evaluation datasets present | Manually rebuilt and reviewed under `data/eval/` | **Pending** |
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

**Self-hosted / deployment:** Optional for Adopt (PO-approved). Cloud vs self-host is graded under **Commercial viability & TCO**. Cloud-only alone does not force Reject or Adopt_with_Conditions. Canonical policy: `data/eval/spikes/599/decision_matrix.json`.

## Decision matrix (canonical JSON)

**Source of truth:** [`data/eval/spikes/599/decision_matrix.json`](../../../data/eval/spikes/599/decision_matrix.json)  
**Version:** 1.3.2  
**Status:** **frozen** (product-owner approved 2026-12-13). Matrix freeze alone does **not** set `ready_for_vendor_poc_compare` or authorize #680/#681 PoC start while the dataset rebuild gate remains open.

| Criterion | Weight |
| --- | ---: |
| Answer-quality evaluation workflows | 22% |
| Platform Judge orchestration (not Judge model quality) | 18% |
| Dataset lifecycle & experiment reproducibility | 15% |
| Multi-provider / BYOK model wiring | 12% |
| Domain-pack evaluation extensibility | 10% |
| Architecture fit & migration cost | 10% |
| Commercial viability & TCO (includes deployment flexibility) | 10% |
| Production observability add-on | 3% |
| **Total** | **100%** |

**Scoring:** Each weighted criterion scored 0–5 using anchors in `decision_matrix.json`. Final = Σ(weight × score/5). Unverified ≠ supported. **No per-criterion floor** for adoption. Aggregate: final &lt; **0.60** → Reject; final ≥ **0.70** with all M1–M10 Pass and no remediation conditions → Adopt; otherwise with all gates Pass and final ≥ 0.60 → Adopt_with_Conditions (**requires** a remediation plan: actions, measurable acceptance criteria, owner, verification milestone). Failing or Unverified mandatory gate → Reject regardless of score. BYOK ≤ 2 implies M6 unmet → Reject. Each PoC finding maps to exactly one criterion (no double-counting). Framework independence, no domain/app SDK, and isolation/privacy are **mandatory only** — Architecture scores effort/friction, not Pass/Fail again.

**Shared Judge quality (not platform-scored):** Accuracy, Human Agreement, Consistency, and Hallucination Detection are measured once on `judge_calibration_cases.json` with fixed System AI `judge` + `kernector.rag-judge.prompts.v1`. Same frozen Judge outputs for both PoCs. Failures block Kernector quality claims; they do not change platform matrix scores. Human Agreement outcomes are Pass / Fail / **Unverified** (insufficient coverage must not Pass). Thresholds and label maps: `decision_matrix.json` → `shared_judge_quality`.

## Models and prompts

Record exact System AI Settings IDs **before any live call** (operator step):

| Role | Source | Recorded ID |
| --- | --- | --- |
| Answer (`chat`) | System AI Settings | _operator fills before live capture_ |
| Judge | System AI Settings (`judge` purpose) | _operator fills before live capture_ |
| Embedding | System AI Settings / runtime | _operator fills before live capture_ |
| Rewrite | System AI Settings / runtime | _operator fills before live capture_ |

**Prompt versions (code/prompts preserved; dataset hashes re-recorded after rebuild):**

- RAG Judge: `kernector.rag-judge.prompts.v1` (see Judge policy under application layer / #484)
- Test Design suggest: `packs/software_delivery/test_design/prompts/suggest_tests.md`
- Test Design generate: `packs/software_delivery/test_design/prompts/` generate prompt

**Offline / no-key mode:** After datasets exist and are approved, Workload A answers may be frozen via `spikes/shared_599/capture.py --mode offline`. Both PoCs must use identical approved outputs. Do not run capture until operators approve the input datasets.

## Workloads (objectives — paths TBA)

Workload paths and fixture layout will be defined during the manual rebuild with
explicit approval per file. High-level objectives remain:

### A — RAG Judge

- Metrics: `context_relevance`, `faithfulness`, `answer_correctness`, `citation_accuracy`, `citation_completeness`
- Scorer: Kernector Judge (`EvaluateRag`); platforms **record** scores

### B — Test Design (code scorers only)

- Scorers: coverage recall/precision vs gold + required-field checks (no Test Design Judge; rubric stays #341)

### C — Turn routing (no model calls)

- Scorer: exact-match `RoutingKind` (+ reason where specified)

## Judge reliability (shared; vendor-neutral)

Canonical definitions: `data/eval/spikes/599/decision_matrix.json` → `shared_judge_quality`.

Run live Kernector Judge on approved `judge_calibration_cases.json` (3× for Consistency). Record System AI `judge` model ID before the first live call. Reuse **identical** frozen scores for both #680 and #681 exports.

| Metric | Pass | Notes |
| --- | --- | --- |
| Accuracy (`factual_correctness` label match) | ≥ 80% pairs | Fail otherwise |
| Human Agreement (all `target_metrics` × human labels) | ≥ 80% exact + per-metric Cohen’s κ ≥ 0.60 | Report per-metric coverage; overall **Unverified** if coverage below minimum (not Pass); missing outputs per matrix rules |
| Consistency (3×; max−min ≤ 0.10 or identical label) | ≥ 90% pairs | Fail otherwise |
| Hallucination Detection (`hallucination_rate` label match) | ≥ 80% of those pairs; report N | Target calibration ≥10 positive and ≥10 negative cases; do not expand dataset without explicit approval |

Native platform Judges may be demoed for plumbing only; they must not enter shared Judge quality metrics or platform weighted scores as quality credit.

When live Judge credentials are unavailable, mark reliability **unverified** and still run offline platform experiments only on **approved** frozen outputs.

## Cost methodology

- Prefer free-tier / self-hosted first; document paid-feature walls
- Measure tokens for the frozen workloads when live Judge runs
- Token cost = `(token_count / pricing_unit) × unit_price` where `pricing_unit` is **1 000** or **1 000 000** as stated by the provider (never multiply raw token counts by per-1K/1M prices without dividing)
- Absolute commercial affordability (S2 monthly TCO, independent of competitor price): preferred ≤ **USD 1 000**/mo; hard ceiling **USD 2 500**/mo (exceeding hard ceiling → Reject unless #599 records an explicit PO commercial waiver). Sole-eligible and both-expensive handling: see `decision_matrix.json` → `commercial_tco`
- **Representative commercial workload (estimate only):** 1 000 RAG ask evaluations/day × 5 metrics × 30 days; 100 Test Design drafts/day; 10 000 routing decisions/day (routing is free of LLM cost)
- **Spend cap for disposable Langfuse-native Judge key (self-hosted only):** USD $5; requires explicit operator approval before use
- Record prices with source URL and verification date

## Migration / replaceability checklist

- Kernector-owned datasets and gold remain in-repo (once rebuilt)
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
4. Use identical approved evaluation inputs, gold, and thresholds.

## Protocol change control

No comparative #680 vs #681 claims until a new freeze is approved after the manual rebuild. Any later change requires explicit approval and rerun of affected experiments.
