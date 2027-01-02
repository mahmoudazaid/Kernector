# Evaluation platform spike (#599)

Human-facing index only. Spike-owned evaluation inputs and protocol live under
`data/eval/spikes/599/`. The ShopNova work-item corpus is shared at
`data/eval/datasets/shopnova/v1/` (#734). Draft review packages copied from the
spike cases live under `data/eval/benchmarks/` and remain unapproved.

| Role | Location |
| --- | --- |
| Protocol | [`data/eval/spikes/599/PROTOCOL.md`](../../../data/eval/spikes/599/PROTOCOL.md) |
| Decision matrix | [`data/eval/spikes/599/decision_matrix.json`](../../../data/eval/spikes/599/decision_matrix.json) |
| Cases, gold, rubrics, prompts, models | `data/eval/spikes/599/` |
| Draft RAG / Test Design / Judge packages | `data/eval/benchmarks/rag/shopnova_599/`, `data/eval/benchmarks/test_design/`, `data/eval/benchmarks/judge_calibration/` |
| #102/#106 RAG suite (independent) | `data/eval/benchmarks/rag/` |
| Shared ShopNova dataset | [`data/eval/datasets/shopnova/v1/`](../../../data/eval/datasets/shopnova/v1/) |
| Shared loaders / scoring | `data/eval/shared/` |
| Dataset pointer | [`data/eval/spikes/599/dataset_ref.json`](../../../data/eval/spikes/599/dataset_ref.json) |
| Results / stale policy | [`data/eval/spikes/599/RESULTS_STATUS.md`](../../../data/eval/spikes/599/RESULTS_STATUS.md) |
| Legacy integration audit | [`data/eval/spikes/599/legacy-audit.md`](../../../data/eval/spikes/599/legacy-audit.md) |
| Validation & PoC evidence dumps | [`evidence/`](evidence/) |
| Langfuse PoC report (#680) | `langfuse.md` _(after PoC)_ |
| LangSmith PoC report (#681) | `langsmith.md` _(after PoC)_ |
| Screenshots | `docs/screenshots/599-langfuse/`, `docs/screenshots/599-langsmith/` |

**Status:** Follow `PROTOCOL.md`. Matrix freeze alone does not start #680/#681;
`ready_for_vendor_poc_compare` remains gated on shared dataset/protocol approval
and owner reapproval of the observed ShopNova corpus SHA-256.
