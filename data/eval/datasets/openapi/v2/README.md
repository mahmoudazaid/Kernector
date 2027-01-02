# OpenAPI public change evaluation dataset v2

This dataset preserves [`../v1/`](../v1/) and adds newly fetched genuine
producer revisions. v1 specification bytes were not copied.

## Provenance

- Producer repository: `https://github.com/openai/openai-openapi`
- Contract path: `openapi.yaml`
- Specs were downloaded from listed commits. Historical revisions were not fabricated.
- Synthetic fixtures are excluded.

## Independent validation

YAML parsing is not OpenAPI compliance. Each stored v2 specification is
checked with `openapi_spec_validator`.

- `openai_8fc7f83b17d2c10bc2025ad503b5de55319e8d6b.yaml` is independently valid.
- `openai_a9b863bda6f269a40990ef413a4cc5262dfecd63.yaml` is independently invalid
  (`oaiMeta` is not an `x-` extension) and remains validation-negative.

## Review status

Expected results in `benchmarks/api_contract/v2/` come from independent YAML
structure review. They were not taken from oasdiff, Kernector, RAG, or LLM
predictions. This review is single-author and is **not** dual-reviewed frozen
ground truth. Acceptance Precision/Recall/F1 remain blocked.

## Scope

Downstream consumer repositories were not independently pinned. Consumer
impact stays `UNKNOWN` until owner-supplied verified consumer evidence exists.
Controlled mutations of the independently valid `openai_8fc7` spec are
stored under `controlled/` and are not genuine historical revisions.

This directory is not a completed benchmark.
