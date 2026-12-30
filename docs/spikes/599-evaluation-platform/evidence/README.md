# Evidence dumps (#599 / #680 / #681)

Mutable experimental outputs only — not frozen inputs.

- PoC capture / cost workbooks / anonymized run logs land here
- #599-owned cases, gold, prompts, rubrics, matrix and protocol remain under
  `data/eval/spikes/599/`
- Shared ShopNova corpus/attachments: `data/eval/datasets/shopnova/v1/`
  (see `data/eval/spikes/599/dataset_ref.json`)
- Draft review packages: `data/eval/benchmarks/rag/shopnova_599/`,
  `data/eval/benchmarks/test_design/`, `data/eval/benchmarks/judge_calibration/`
- Result provenance / stale policy: `data/eval/spikes/599/RESULTS_STATUS.md`
- #102/#106 offline harness: `data/eval/datasets/rag/v1/` and
  `data/eval/benchmarks/rag/` (independent of the 135-case ShopNova draft)
- Shared loaders, schemas, validation, scoring and reporting:
  `data/eval/shared/`
- Shared spike validators/capture runners are intentionally not on this branch
  (#599: no experimental code on `main`)
