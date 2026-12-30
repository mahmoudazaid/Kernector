# Shared evaluation infrastructure

Canonical home for reusable evaluation datasets, benchmarks, and utilities.
Spike runners, results, dashboards, and architecture decisions stay under
`spikes/` or `docs/spikes/`.

Issue: [#758](https://github.com/mahmoudazaid/Kernector/issues/758).

## Layout

```text
data/eval/
├── datasets/
│   ├── shopnova/v1/                 # ShopNova SSOT (corpus, attachments, provenance)
│   ├── shopnova/source_snapshots/v1/  # sanitized ShopNova source manifest
│   ├── erpnext/source_snapshots/v1/   # sanitized ERPNext source manifest
│   ├── frappe/source_pins/v1/         # clean Frappe pin verification
│   ├── rag/v1/                      # #102/#106 RAG corpus
│   ├── openapi/v1/                  # Public OpenAPI revision pairs
│   ├── openapi/v2/                  # Newly fetched genuine OpenAPI revisions plus controlled mutations
│   └── private/                     # Local confidential datasets and source zips
├── benchmarks/
│   ├── rag/             # #102/#106 suite plus draft #599 ShopNova RAG
│   ├── test_design/     # Draft #599 review candidates
│   ├── judge_calibration/  # Draft #599 review candidates
│   ├── code_dependencies/  # Draft Graphify review candidates
│   ├── code_dependencies/v2/  # 30 prospective proposed-change scenarios
│   ├── change_impact/   # Ineligible #734 candidates pending snapshots
│   ├── change_impact/v2/ # v1 IDs plus replacement candidates; still ineligible
│   ├── api_contract/    # OpenAPI expected labels (not acceptance-grade)
│   ├── api_contract/v2/ # Genuine v2 OpenAPI pairs plus controlled revision pairs
│   ├── api_downstream_impact/  # UNKNOWN until consumer evidence exists
│   └── api_downstream_impact/v2/  # UNKNOWN until consumer evidence exists
├── shared/              # Loaders, schemas, scoring, validation, reporting
├── spikes/              # Spike-owned harnesses and historical evidence
├── REVIEW.md            # Dual-review, adjudication, and freeze workflow
├── HUMAN_REVIEW.md      # Readiness matrix and owner actions
└── private/             # Compatibility private root used by #734 docs
```

See [`INVENTORY.md`](INVENTORY.md), [`MIGRATION.md`](MIGRATION.md),
[`REVIEW.md`](REVIEW.md), and [`HUMAN_REVIEW.md`](HUMAN_REVIEW.md).

Draft packages are review candidates. JSON files and unit tests do not
approve ground truth.

## Architecture

Applicable ADRs:

- [ADR 0001](../../docs/adr/0001-domain-agnostic-knowledge-foundation.md) — shared utilities stay domain-agnostic
- [ADR 0008](../../docs/adr/0008-group-modules-by-concern.md) — local eval-tree organization
- [ADR 0017](../../docs/adr/0017-architecture-governance-and-extension-standards.md) §2 — no new ADR; this is a local refactor
- [ADR 0021](../../docs/adr/0021-api-contract-change-detection.md) — production must not import spike harnesses
- [ADR 0022](../../docs/adr/0022-code-usage-evidence-port.md) — Proposed; #608 remains spike-owned

Approval requirements that this change preserves:

- ShopNova `integrity_status` remains `corpus_hash_drift_awaiting_reapproval`
- `require_approved_corpus` still fail-closes until owner reapproval
- OpenAPI labels remain single-author (`dual_reviewed: false`, `acceptance_grade: false`)
- #599 protocol remains Draft; copied labels stay review candidates
- #734 eligibility requires verifiable historical snapshots

Production `domain/`, `application/`, and `composition/` must not import
`data.eval.shared` or spike `contracts`. The RAG CLI loads JSON by path.
Prediction adapters load `cases.json` through `shared.loaders.prediction`.

## Datasets

| Dataset | Path | Hash / status |
| --- | --- | --- |
| ShopNova v1 | `datasets/shopnova/v1/` | Observed `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195`; approved pin `5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58`; drift awaiting reapproval; 589 tickets |
| ShopNova source snapshot v1 | `datasets/shopnova/source_snapshots/v1/` | Content tree `b3789fbbe27f31fe4704a92b94c193bf6cab056173dcd957e9200035b5291d0b`; archive local-only |
| ERPNext source snapshot v1 | `datasets/erpnext/source_snapshots/v1/` | Content tree `78f557de19a8050400b8f671e32e3a1d9265b7605fa2e9d33e56bf91afb6c696`; pin HEAD `316a03a7…` |
| Frappe source pin v1 | `datasets/frappe/source_pins/v1/` | Clean HEAD `314dec450f578db4f4cd1987b152563648b32010` |
| RAG v1 | `datasets/rag/v1/` | Corpus `68339bc7ba109eacc589e1b4164d9363ce0df303997666bfb5142a5df21ce117` |
| OpenAPI v1 | `datasets/openapi/v1/` | Spec hashes in `dataset_meta.json`; not acceptance-grade |
| OpenAPI v2 | `datasets/openapi/v2/` | Newly fetched genuine specs; v1 preserved; not acceptance-grade |

Private datasets: set `KERNECTOR_EVAL_PRIVATE_DATASET_ROOT` or place files under
`datasets/private/` or the compatibility path `private/`. Never commit them.

## Offline RAG command (#102 / #106)

The default command is **unconditionally offline** (`--judge-mode off`): it never reads `OPENROUTER_API_KEY` to choose behavior, never calls OpenRouter or Ollama, and always records `mode: offline` on `kernector.eval.v1`.

`--judge-mode live` is a separate quality path. It still writes the #102 JSON/Markdown reports, then also runs configured RAG on a **temporary Chroma** copy of this eval corpus (never `data/chroma`) and scores `kind=ask` cases with the deployment Judge from **System AI Settings → AI Defaults** (Settings-only; #576).

```bash
uv run python -m presentation.cli.evaluate [--output DIR] [--judge-mode off|live|fake|auto]
```

Default `--output` is `output/eval`. Default `--judge-mode` is `off`.

| Mode | Writes |
| --- | --- |
| `off` | `eval-report.json`, `eval-report.md` |
| `live` / `fake` / `auto` | those files **plus** `rag-judge-report.json` and `rag-judge-report.csv` |

`auto` runs live only when answer RAG and Judge config are both valid. It never substitutes fake scores. Do not commit generated reports.

### Answer model versus Judge model

Two distinct calls. Never conflate them.

1. **Answer model under test** — `LLM_PROVIDER` / `OPENROUTER_MODEL` or Ollama. Generates the visible RAG answer. A live quality run that uses `DeterministicChatModel` as the answer model is invalid.
2. **Judge model** — System AI Settings → AI Defaults (`judge` purpose). Scores the already-generated answer. Prompt version: `kernector.rag-judge.prompts.v1`. There is no env Judge path (`RAG_JUDGE_*` retired in #577).

`--judge-mode off` still uses `DeterministicChatModel` for the #102 offline report. That path is not a live quality gate.

Judge scores are model opinions, not ground truth.

### RAG suite files

| File | Role |
| --- | --- |
| `datasets/rag/v1/corpus.json` | Small documents (single-source, overlapping cross-source, conflicting SLA pair, novel `future-connector`, Software Delivery `user_story`/`srs`). There is no irrelevant-only document. |
| `benchmarks/rag/cases.json` | Required #102 classes and Judge-eligible ask queries. Labels are not stored here. |
| `benchmarks/rag/ground_truth.json` | Existing committed labels (`expected_source_ids`, `reference_answer`, citations). |
| `shared/schemas/` | Strict JSON Schemas for Judge reports, baselines, and ask-case extensions. |
| `benchmarks/rag/baselines/rag-judge-baseline.json` | Unaccepted placeholder until a live human review. `allowed_drop` here is advisory; gate tolerance is caller/policy-owned and recorded on the Judge report. |
| `benchmarks/rag/human_review.md` | DoD live-review record (not filled by pytest). |
| `benchmarks/rag/shopnova_599/` | Independent draft #599 RAG review candidates. Not the #102/#106 suite. |

`schema_version` for the offline suite is `kernector.eval.v1`. Judge reports use `kernector.rag-judge.v1`.

Ask cases are the only Judge-eligible kind. `retrieve`, `pack_off`, and `invoke_tool` stay on the offline harness and are never Judged. The Software Delivery ask (`sd-password-reset-ask`) asks how long a password-reset email code is valid; it is not pack-shaped (no “assess the risk” / generate-tests).

The irrelevant case uses a query with no lexical overlap so BM25 returns no evidence. The pack-off query is risk-shaped (`assess the risk of checkout`) while packs stay disabled. There is no `invoke_tool` case while the Software Delivery registry is empty (#285). The `tool` class is not required until a real tool lands; offline eval exits `0`.

### Skip reasons

Coverage marks a class `skipped` only when:

- `no_case_configured` — the suite has no case of that class
- `tool_unavailable` — the injected `invoke` seam is absent. Composition always
  wires `InvokeTool`, so this cannot occur through the CLI; it exists for callers
  that construct `EvaluateKnowledge` with `invoke=None`.

The CLI exits `1` when any required class is skipped with `no_case_configured`.
`tool` is optional until restored with the first real tool under
`packs/software_delivery/tools/` (#285).

Missing live credentials never skip a #102 case and never change `mode`. `--judge-mode auto` without ready Judge/answer config is a loud skip (exit `2`), not a fake run.

## Using shared assets from a spike

1. Read datasets from `datasets/<name>/<version>/`. Do not copy corpus files into the spike tree.
2. Put spike-only cases, labels, runners, and results under `spikes/<id>/`.
3. Import reusable contracts from `shared.*` after adding `data/eval` to `sys.path`.
4. Keep historical evidence in place. Do not rewrite accepted hashes or approval status.
5. Load prediction inputs without opening ground-truth files.
