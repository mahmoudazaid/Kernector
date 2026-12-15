# #734 Configuration F — Competitor evidence log

Verification date: 2026-03-15  
Measured benchmark results: **not_executed** (documented claims only).

## Rules

- Missing documentation ≠ `VERIFIED_UNSUPPORTED`.
- Do not invent pricing, customers, features, or measured scores.
- Hands-on gaps → `INCONCLUSIVE` / `blocked_no_access` / `documentation_only`.
- Atlas (F10) remains a future capability assessment until an approved DB-impact scenario and ground truth exist.

## Official sources reviewed

| ID | Competitor | URL | Notes |
|---|---|---|---|
| F1 | Atlassian Jira Planner / Rovo / Teamwork Graph | https://www.atlassian.com/software/rovo | Also Planner / Jira AI pages |
| F2 | Optic | https://www.useoptic.com/docs | optic.dev empty; GitHub wiki; repo ARCHIVED |
| F3 | itemis ANALYZE | https://www.itemis.com/en/products/itemis-analyze/ | Docs-only |
| F4 | Teamscale | https://teamscale.com/ | Docs-only |
| F5 | PactFlow | https://pactflow.io/ | Docs site also reviewed |
| F6 | Bump.sh | https://bump.sh/ | Docs-only |
| F7 | CodeScene | https://codescene.com/ | Docs-only |
| F8 | Tricentis SeaLights | https://www.tricentis.com/ | SeaLights product URL 404 → inconclusive |
| F9 | Sourcegraph | https://sourcegraph.com/ | Docs-only |
| F10 | Atlas | https://atlasgo.io/ | Future DB assessment |

## Execution status

All P0 (F1–F5): `documentation_only` — hands-on prioritized, access not completed in this pass.  
F6–F7, F9: `documentation_only` (time-boxed).  
F8: `inconclusive` (SeaLights page unavailable).  
F10: `not_applicable_future`.

## Files

- `feature_matrix.json` — capability cells + Kernector IMPLEMENTED/PLANNED/EXPERIMENTAL
- `market_entry_recommendations.json` — RETAIN/IMPROVE/INTEGRATE/DEFER/REASSESS hypotheses
