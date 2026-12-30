# Evaluation asset inventory (#758)

Inventory of reusable assets after the shared-infrastructure migration.
Experimental results are listed only to record that they were **not** moved.
Draft packages are review candidates, not approved ground truth.

## Migrated or already canonical

| Asset | Current path | Notes |
| --- | --- | --- |
| ShopNova v1 corpus, attachments, provenance | `datasets/shopnova/v1/` | Already SSOT on `main`. Bytes unchanged. 589 tickets. 72 attachments. |
| ShopNova source snapshot v1 | `datasets/shopnova/source_snapshots/v1/` | Sanitized manifest. Private `source.zip` gitignored. Recorded HEAD does not identify evaluated source. |
| ERPNext source snapshot v1 | `datasets/erpnext/source_snapshots/v1/` | Dirty tree captured because lockfile differed from pin. Included source hashed. |
| Frappe source pin v1 | `datasets/frappe/source_pins/v1/` | Clean working tree verified against pin HEAD. |
| RAG corpus | `datasets/rag/v1/corpus.json` | Copied from `data/eval/corpus.json`. SHA-256 `68339bc7ba109eacc589e1b4164d9363ce0df303997666bfb5142a5df21ce117`. |
| RAG prediction inputs | `benchmarks/rag/cases.json` | Split from legacy combined `cases.json`. 9 cases. |
| RAG ground truth | `benchmarks/rag/ground_truth.json` | Existing #102/#106 labels only. 8 rows. No generated labels. |
| RAG JSON schemas | `shared/schemas/rag-judge-*.json` | Moved from `data/eval/schema/`. |
| RAG baseline placeholder | `benchmarks/rag/baselines/rag-judge-baseline.json` | Still `accepted: false`. |
| RAG human review record | `benchmarks/rag/human_review.md` | Unfilled DoD record. |
| #599 RAG draft package | `benchmarks/rag/shopnova_599/` | 135 cases and gold labels copied for review. Answers not regenerated. Protocol Draft. Independent of #102/#106. |
| #599 test-design draft package | `benchmarks/test_design/` | 30 cases and gold labels copied for review. |
| #599 judge-calibration draft package | `benchmarks/judge_calibration/` | 30 local cases. Protocol target remains 800. |
| OpenAPI public specs | `datasets/openapi/v1/` | Copied from `feat/733-comparative-benchmark` without modifying that branch. |
| OpenAPI public specs v2 | `datasets/openapi/v2/` | Newly fetched genuine revisions. v1 bytes preserved. Not acceptance-grade. |
| OpenAPI controlled specs v2 | `datasets/openapi/v2/controlled/` | 8 controlled mutations of the independently valid public `openai_8fc7` spec. Not genuine historical revisions. |
| OpenAPI expected labels | `benchmarks/api_contract/v1/ground_truth.json` | Copied from #733 `expected_results.json`. Review flags unchanged. |
| API contract draft package | `benchmarks/api_contract/` | Historical 5 pairs, 9 identity no-change pairs, 38 controlled mutations. Independent OpenAPI validation: 2 valid / 7 invalid public specs. Applicability: 38 candidate, 28 executed, 10 `NOT_APPLICABLE`. |
| Graphify diagnostic draft labels | `benchmarks/code_dependencies/` | 30 #733 review candidates. Retrieval scores excluded. Batches 1–6 owner decisions recorded; labels unfrozen. Historical scores are diagnostic, not acceptance-grade. |
| Graphify prospective draft labels | `benchmarks/code_dependencies/v2/` | 30 prospective proposed-change scenarios. t170u finding corrections applied. Diagnostic t170u comparison recorded separately. Eligible freeze count is 0. Prospective, not historical. ShopNova snapshot has no unit tests. |
| Change-impact draft candidates | `benchmarks/change_impact/` | 30 ShopNova IDs. Eligible core count 0. Snapshots not reconstructed. |
| Change-impact draft candidates v2 | `benchmarks/change_impact/v2/` | 33 candidates including 3 replacement candidates. Eligible core count 0. Snapshots not reconstructed. |
| API downstream draft rows | `benchmarks/api_downstream_impact/` | 52 rows. All `UNKNOWN` pending consumer evidence. Not true negatives. |
| API contract draft package v2 | `benchmarks/api_contract/v2/` | 2 genuine historical pairs plus 8 controlled pairs (3 breaking / 5 non-breaking). Historical and controlled rows stay separate. Eligible freeze count is 0. |
| API downstream draft rows v2 | `benchmarks/api_downstream_impact/v2/` | 15 rows. All `UNKNOWN` pending consumer evidence, including 8 controlled pairs. |
| Reusable #734 contracts | `shared/{loaders,schemas,scoring,validation,reporting}/` | Canonical modules. |
| #734 contract shims | `spikes/734/contracts/*.py` | Backward-compatible re-exports. |

## Kept spike-owned

| Asset | Path | Reason |
| --- | --- | --- |
| #734 cases, GT, runs, dashboards, competitor matrices | `spikes/734/` | Spike-specific labels, results, and reports. |
| #734 `source_identity`, `competitor_matrix`, `manual_baseline` | `spikes/734/contracts/` | Depend on spike or connector identity rules. |
| #608 harness, draft manifest, runs | `spikes/608/` | Manifest `status=draft`. Not a completed shared benchmark. |
| #599 rubrics source copies and judge prompts | `spike/599-evaluation-platform` | Protocol Draft. Draft copies here are for review only. |
| #733 comparative dashboard and run outputs | `feat/733-comparative-benchmark` only | Experimental results. Not migrated. |

## Not migrated

- #599 experimental results
- #733 dashboard, overlays, and run history
- Private corpora and credentials
- Approved or frozen ground truth for the new draft packages

## Duplicate check

After migration, committed corpus bytes exist once per dataset:

- ShopNova: `datasets/shopnova/v1/corpus.json`
- RAG: `datasets/rag/v1/corpus.json`
- OpenAPI v1: `datasets/openapi/v1/specs/`
- OpenAPI v2: `datasets/openapi/v2/specs/`
- OpenAPI v2 controlled: `datasets/openapi/v2/controlled/`

Legacy `data/eval/corpus.json`, `data/eval/cases.json`, `data/eval/schema/`, and `data/eval/baselines/` were removed after hash verification.

## Ground Truth readiness matrix

Passing JSON layout or unit tests does not mark a benchmark ready.
See [`HUMAN_REVIEW.md`](HUMAN_REVIEW.md) for the full matrix and owner actions.

| Benchmark | Available | Draft | Reviewed | Approved | Eligible | Blocked | Missing Evidence | Next Action |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RAG #102/#106 | 9 / 8 | 0 | committed_suite | unaccepted baseline | 8 labeled | live baseline | live human review | Keep independent |
| RAG ShopNova #599 | 135 | 135 | 0 | 0 | 0 | protocol Draft | dual review | Two independent reviewers |
| Test Design | 30 | 30 | 0 | 0 | 0 | protocol Draft | dual review | Two independent reviewers |
| Judge calibration | 30 | 30 | 0 | 0 | 0 | target 800 | 770 cases | Review 30; request remaining |
| Code dependencies | 30 | 30 | 0 | 0 | 0 | snapshot-bound draft labels | dual review, freeze, impacted tests | Supply requested evidence |
| Code dependencies prospective v2 | 30 | 30 | 0 | 0 | 0 | prospective draft; eligible freeze count is 0 | dual review, freeze; ShopNova snapshot has no unit tests | Owner-review; do not freeze |
| Change impact | 30 v1 / 33 v2 | 30 / 33 | 0 | 0 | 0 | 30 / 33 | snapshots, cutoff, outcomes | Request historical evidence; do not reconstruct |
| API contract | 5+9+38 v1; 2 historical + 8 controlled v2 | 52 / 10 | single-author historical | 0 | 0 | 7 invalid public specs; 10 `NOT_APPLICABLE`; controlled v2 draft | second reviewer | Dual-review; keep controlled separate from historical |
| API downstream impact | 52 v1 / 15 v2 | 67 | 0 | 0 | 0 | 67 | consumer evidence | Keep UNKNOWN until verified consumer evidence exists |
