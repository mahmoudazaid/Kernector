# Dataset validation — `data/eval/spikes/599` (2026-12-11)

## Verdict

**Not ready** for vendor PoCs as proof of Kernector LLM / Judge / live Test Design quality.  
**OK** for deterministic routing regression and for platform plumbing experiments that explicitly label offline/synthetic inputs.

Machine-readable report: [dataset_validation_2026-12-11.json](./dataset_validation_2026-12-11.json)  
Re-run: `uv run python -m spikes.shared_599.validate_datasets`

## What was checked

| Area | Method | Result |
| --- | --- | --- |
| Fixture IDs / maps | cases ↔ rag_case_map ↔ workload_a ↔ gold_rag | Pass |
| Prompt/policy hashes | `hashes.json` vs current files | Pass |
| Corpus presence | every `expected_source_ids` in `corpus.json` | Pass |
| Corpus grounding | reference claims substring-checked in corpus texts | Pass |
| Frozen BM25 hits | expected sources ⊆ retrieved (offline outputs) | Pass |
| BM25 repro | re-run `RetrieveRequest` vs frozen hit ids | Pass (identical) |
| Routing | re-run `classify_turn` vs `gold_routing.json` | Pass (8/8) |
| Test Design contract | selected/generated ids & required fields vs gold | Pass (synthetic) |
| Workload A answers | independent Kernector LLM ask | **Fail** — `answer_source=reference_answer` |
| Judge reliability | live EvaluateRag 3×90 | **Fail** — not run; no model IDs in PROTOCOL |
| Live Test Design | Suggest/Generate | **Fail** — hand-authored `test_design_evidence.json` |

## Critical finding (circular RAG gold)

`outputs/workload_a.json` sets `answer` equal to `reference_answer` for all six ask cases.  
`gold_rag.json` previously marked `approved` with near-perfect scores against those same answers — tautological, not independent evaluation.

Corrective action: gold statuses updated (`draft_pending_live_capture` / `validated_deterministic` / `approved_synthetic_contract`); PROTOCOL gate table added.

## Required before closing the LLM gates

1. Record Answer / Judge / Embedding / Rewrite System AI Settings IDs in PROTOCOL.
2. Implement and run `spikes/shared_599/capture.py --mode live` (real ask path).
3. Human-review live answers and citations; replace offline observations.
4. Run Judge reliability 3×90; store scores under `evidence/`.
5. Optionally run live Test Design Suggest/Generate; keep synthetic contract as a separate smoke tier.
6. Re-run `validate_datasets`; set `ready_for_vendor_poc_compare=true` only when LLM gates pass.
