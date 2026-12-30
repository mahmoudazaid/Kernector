# ShopNova source snapshot v1

Immutable inventory of the local ShopNova application tree evaluated by #733.

Committed files:

- `manifest.json` — sanitized snapshot inventory, hashes, and policy
- `provenance_comparison.json` — recorded Git HEAD versus snapshot contents
- `graphify_bindings.json` — Graphify index compatibility against this snapshot
- `tree/` — extracted ShopNova source files used for citation verification

Citation verification defaults to `tree/`. Environment variable
`SHOPNOVA_SOURCE_ROOT` may override that path. The gitignored zip archive
remains local-only.

The ShopNova Jira corpus remains in `datasets/shopnova/v1/` and keeps SHA-256
`216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195`.

Recorded Git HEAD `e582e48bf52167e8f7a43f782766b972b5d7cfec` does not identify
the evaluated ShopNova source: 0/16 expected files match that commit.

Do not overwrite this snapshot. Content changes require `v2`.
