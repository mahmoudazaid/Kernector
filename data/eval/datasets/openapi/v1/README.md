# OpenAPI public change evaluation dataset v1

This dataset is separate from ShopNova and the private corpus. It exists
because those corpora have no same-contract OpenAPI revision pairs.

## Provenance

- Producer repository: `https://github.com/openai/openai-openapi`
- Contract path: `openapi.yaml`
- Contract identity: OpenAI API (`info.title`)
- Specs were copied from the listed commits. Historical revisions were not
  fabricated.
- Synthetic pets fixtures used by runtime Config D/E/H remain labeled
  `runtime_not_dataset` and are not part of this dataset.

## Review status

Expected results in [`../../../benchmarks/api_contract/v1/ground_truth.json`](../../../benchmarks/api_contract/v1/ground_truth.json) come from independent YAML
structure review of the stored specs (path, schema, parameter, and
required-list diffs, plus docs-stripped equality). They were not taken from
oasdiff, Kernector, RAG, or LLM predictions.

This review is single-author and is **not** dual-reviewed frozen ground
truth. Acceptance Precision/Recall/F1 remain blocked.

## Scope

Graphify consumer-code, requirement, and test impact are `NOT_APPLICABLE`
for these pairs: the dataset records OpenAPI revisions only. Downstream
consumer repositories were not independently pinned here.

## Files

- `manifest.json` — pair identities, commits, timestamps, SHA-256 of specs
- `dataset_meta.json` — canonical dataset id, legacy path, and spec hashes
- `specs/` — original OpenAPI YAML bytes named by commit
- Ground truth: [`../../../benchmarks/api_contract/v1/ground_truth.json`](../../../benchmarks/api_contract/v1/ground_truth.json)
