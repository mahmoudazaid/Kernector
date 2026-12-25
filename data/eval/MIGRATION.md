# Migration mapping (#758)

Old paths map to the shared tree. Spike branches adopt this after the PR merges
to `main`. Do not rewrite historical spike evidence in this change.

Draft packages copied for review are not approved ground truth.

## Path mapping

| Old path | New path |
| --- | --- |
| `data/eval/corpus.json` | `data/eval/datasets/rag/v1/corpus.json` |
| `data/eval/cases.json` | `data/eval/benchmarks/rag/cases.json` + `data/eval/benchmarks/rag/ground_truth.json` |
| `data/eval/schema/` | `data/eval/shared/schemas/` |
| `data/eval/baselines/rag-judge-baseline.json` | `data/eval/benchmarks/rag/baselines/rag-judge-baseline.json` |
| `data/eval/human_review.md` | `data/eval/benchmarks/rag/human_review.md` |
| `data/eval/datasets/shopnova/v1/` | unchanged |
| `data/eval/datasets/openapi_public_change_eval/v1/` (#733) | `data/eval/datasets/openapi/v1/` |
| `data/eval/datasets/openapi_public_change_eval/v1/expected_results.json` (#733) | `data/eval/benchmarks/api_contract/v1/ground_truth.json` |
| `spike/599-evaluation-platform` RAG/TD/JC cases and gold | `data/eval/benchmarks/{rag/shopnova_599,test_design,judge_calibration}/` as draft review candidates |
| #733 Graphify diagnostic file labels | `data/eval/benchmarks/code_dependencies/` as draft review candidates |
| #733 controlled mutation catalog | `data/eval/benchmarks/api_contract/` mutation intent only; private bodies stay local |
| `data/eval/spikes/734/contracts/{dataset,cases,predictions,ground_truth,evidence,evaluation_modes,freeze}.py` | `data/eval/shared/{loaders,schemas}/` |
| `data/eval/spikes/734/contracts/{scoring,offline_scorer,comparative_metrics,outcomes}.py` | `data/eval/shared/scoring/` |
| `data/eval/spikes/734/contracts/{citation_validation,eligibility,leakage}.py` | `data/eval/shared/validation/` |
| `data/eval/spikes/734/contracts/report.py` | `data/eval/shared/reporting/report.py` |
| `data/eval/private/` | still valid; canonical private root is `data/eval/datasets/private/` |

## #734

Already on `main`. After merge:

1. Keep using `from contracts...` or switch to `shared.*`.
2. Continue loading ShopNova from `datasets/shopnova/v1/`.
3. Keep cases, GT, runs, and dashboards under `spikes/734/`.
4. Honor `corpus_hash_drift_awaiting_reapproval` until owner reapproval.
5. Do not regenerate historical `deliverables/` in this migration.
6. Treat `benchmarks/change_impact/` as ineligible draft candidates until historical snapshots exist.

## #733

On `feat/733-comparative-benchmark` after this PR merges:

1. Rebase or merge `main`.
2. Point OpenAPI loaders at `datasets/openapi/v1/` and `benchmarks/api_contract/v1/ground_truth.json`.
3. Keep comparative dashboard, overlays, and run outputs on the spike branch.
4. Do not treat the OpenAPI labels as dual-reviewed or acceptance-grade.
5. Reuse ShopNova from the shared SSOT. Do not add a second corpus copy.
6. Treat `benchmarks/code_dependencies/` as review candidates, not Graphify scores.

## #599

On `spike/599-evaluation-platform` after this PR merges:

1. Rebase or merge `main`.
2. Point dataset refs at `datasets/shopnova/v1/`.
3. Keep the spike branch copies while the protocol is Draft.
4. Review the draft packages under `benchmarks/rag/shopnova_599/`, `benchmarks/test_design/`, and `benchmarks/judge_calibration/` without regenerating answers.
5. Do not migrate #599 experimental results into `shared/`.
6. Preserve the #102/#106 RAG suite independently of the 135-case ShopNova draft package.

## Compatibility

- `composition.evaluate` reads the new RAG paths and merges ground truth by case id.
- Combined labeled `cases.json` files used by tests still load.
- #734 tests and scripts keep `contracts` imports through shims.
- Fingerprints that hash the RAG cases file will change because labels moved to `ground_truth.json`. The committed baseline remains unaccepted.
- Prediction adapters should load `cases.json` only.
