# #599 evaluation artifacts

Spike-owned evaluation inputs for the evaluation-platform PoC. The ShopNova
work-item corpus is **not** duplicated here. While `PROTOCOL.md` remains Draft,
these case and gold copies stay in this directory. Shared draft packages under
`data/eval/benchmarks/` are review candidates copied from these files; they are
not approved ground truth and answers were not regenerated.

| Path | Role |
| --- | --- |
| `dataset_ref.json` | Pointer + integrity status for shared ShopNova v1 |
| `PROTOCOL.md` | Evaluation protocol |
| `decision_matrix.json` | Vendor decision matrix |
| `model_config.json` | Model / runtime configuration |
| `judge_prompts.json` / `evaluation_rubrics.json` | Judge prompts and rubrics |
| `judge_calibration_cases.json` | Calibration cases (30 available / 800 required) |
| `rag_cases.json` / `rag_gold_labels.json` | RAG evaluation cases + gold |
| `test_design_cases.json` / `test_design_gold_labels.json` | Test Design cases + gold |
| `routing_cases.json` | Routing / approval cases |
| `RESULTS_STATUS.md` | Provenance / stale-result policy |
| `legacy-audit.md` | Legacy integration audit |

Shared dataset (single source of truth):
[`../../datasets/shopnova/v1/`](../../datasets/shopnova/v1/)
(`kernector.datasets.shopnova.v1`, introduced by #734). Load it with
`data/eval/shared/loaders/dataset.py`.

Draft review packages (independent of #102/#106 `benchmarks/rag/`):

- [`../../benchmarks/rag/shopnova_599/`](../../benchmarks/rag/shopnova_599/)
- [`../../benchmarks/test_design/`](../../benchmarks/test_design/)
- [`../../benchmarks/judge_calibration/`](../../benchmarks/judge_calibration/)

Docs: [`../../../../docs/spikes/599-evaluation-platform/`](../../../../docs/spikes/599-evaluation-platform/).

## Integrity

Observed corpus SHA-256 matches the shared dataset pin
(`216d60511d5a…`). Prior approved SHA (`5dcef253a29f…`) remains drifted.
Record `integrity_status=corpus_hash_drift_awaiting_reapproval` on any run
that depends on this corpus until the owner reapproves.
