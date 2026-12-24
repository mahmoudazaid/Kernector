# Evaluation asset inventory (#758)

Inventory of reusable assets after the shared-infrastructure migration.
Experimental results are listed only to record that they were **not** moved.

## Migrated or already canonical

| Asset | Current path | Notes |
| --- | --- | --- |
| ShopNova v1 corpus, attachments, provenance | `datasets/shopnova/v1/` | Already SSOT on `main`. Bytes unchanged. 72 attachments. |
| RAG corpus | `datasets/rag/v1/corpus.json` | Copied from `data/eval/corpus.json`. SHA-256 `68339bc7ba109eacc589e1b4164d9363ce0df303997666bfb5142a5df21ce117`. |
| RAG prediction inputs | `benchmarks/rag/cases.json` | Split from legacy combined `cases.json`. |
| RAG ground truth | `benchmarks/rag/ground_truth.json` | Existing #102/#106 labels only. No generated labels. |
| RAG JSON schemas | `shared/schemas/rag-judge-*.json` | Moved from `data/eval/schema/`. |
| RAG baseline placeholder | `benchmarks/rag/baselines/rag-judge-baseline.json` | Still `accepted: false`. |
| RAG human review record | `benchmarks/rag/human_review.md` | Unfilled DoD record. |
| OpenAPI public specs | `datasets/openapi/v1/` | Copied from `feat/733-comparative-benchmark` without modifying that branch. |
| OpenAPI expected labels | `benchmarks/api_contract/v1/ground_truth.json` | Copied from #733 `expected_results.json`. Review flags unchanged. |
| Reusable #734 contracts | `shared/{loaders,schemas,scoring,validation,reporting}/` | Canonical modules. |
| #734 contract shims | `spikes/734/contracts/*.py` | Backward-compatible re-exports. |

## Kept spike-owned

| Asset | Path | Reason |
| --- | --- | --- |
| #734 cases, GT, runs, dashboards, competitor matrices | `spikes/734/` | Spike-specific labels, results, and reports. |
| #734 `source_identity`, `competitor_matrix`, `manual_baseline` | `spikes/734/contracts/` | Depend on spike or connector identity rules. |
| #608 harness, draft manifest, runs | `spikes/608/` | Manifest `status=draft`. Not a completed shared benchmark. |
| #599 gold labels, rubrics, judge prompts | `spike/599-evaluation-platform` only | Protocol Draft. Not on `main`. |
| #733 comparative dashboard and run outputs | `feat/733-comparative-benchmark` only | Experimental results. Not migrated. |

## Not migrated

- #599 experimental results and gold
- #733 dashboard, overlays, and run history
- Private corpora and credentials
- Placeholder cases presented as completed `test_design` or `change_impact` benchmarks

## Duplicate check

After migration, committed corpus bytes exist once per dataset:

- ShopNova: `datasets/shopnova/v1/corpus.json`
- RAG: `datasets/rag/v1/corpus.json`
- OpenAPI: `datasets/openapi/v1/specs/`

Legacy `data/eval/corpus.json`, `data/eval/cases.json`, `data/eval/schema/`, and `data/eval/baselines/` were removed after hash verification.
