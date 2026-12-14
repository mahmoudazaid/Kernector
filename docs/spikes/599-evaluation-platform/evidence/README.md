# Evidence dumps (#599 / #680 / #681)

Mutable experimental outputs only — not frozen inputs.

- PoC capture / cost workbooks / anonymized run logs land here
- #599-owned cases, gold, prompts, rubrics, matrix and protocol remain under
  `data/eval/spikes/599/`
- Shared ShopNova corpus/attachments: `data/eval/datasets/shopnova/v1/`
  (see `data/eval/spikes/599/dataset_ref.json`)
- Result provenance / stale policy: `data/eval/spikes/599/RESULTS_STATUS.md`
- Offline harness for production CLI remains at `data/eval/` (`cases.json`,
  `corpus.json`, schemas, baseline)
- Shared spike validators/capture runners are intentionally not on this branch
  (#599: no experimental code on `main`)
