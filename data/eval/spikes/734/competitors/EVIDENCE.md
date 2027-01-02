# #734 Configuration F — Competitor evidence log

Verification date: **2026-12-30** (revalidated from **2026-12-15**)  
Measured benchmark results: **not_executed** (documented claims only). Graphify Commercial (F14) is documentation-only; Graphify Open Source is a separate evaluated tool, not F14.

## Rules

- Missing documentation ≠ `VERIFIED_UNSUPPORTED`.
- Do not invent pricing, customers, features, or measured scores.
- Hands-on gaps → `INCONCLUSIVE` / `blocked_no_access` / `documentation_only`.
- Atlas (F10) remains a future capability assessment until an approved DB-impact scenario and ground truth exist.
- Record verification date separately from original publication dates.
- Do not infer market share from logos, job ads, offices, or partner listings alone.

## Official sources reviewed

| ID | Competitor | URL | Notes |
|---|---|---|---|
| F1 | Atlassian Jira Planner / Rovo / Teamwork Graph | https://www.atlassian.com/software/rovo | Cloud-first; DC→Cloud Teamwork Graph migration materials; vendor independence VERIFIED_UNSUPPORTED |
| F2 | Optic | https://github.com/opticdev/optic/wiki | useoptic.com NXDOMAIN; GitHub wiki; repo ARCHIVED 2026-01-12 (Atlassian) |
| F3 | itemis ANALYZE | https://www.itemis.com/en/products/itemis-analyze/ | German industrial/automotive cases |
| F4 | Teamscale | https://teamscale.com/ | CQSE; BMW / MAN case materials |
| F5 | PactFlow | https://pactflow.io/ | SmartBear; contract testing |
| F6 | Bump.sh | https://bump.sh/ | API docs / change notifications |
| F7 | CodeScene | https://codescene.com/ | Behavioral code analysis |
| F8 | Tricentis SeaLights | https://docs.tricentis.com/all/manuals/sealights.htm | Marketing page 404 → Tricentis docs; SaaS quality intelligence under Tricentis |
| F9 | Sourcegraph | https://sourcegraph.com/ | Code search / Cody |
| F10 | Atlas | https://atlasgo.io/ | Future DB assessment |
| F11 | CAST Imaging | https://www.castsoftware.com/ | Application intelligence / imaging; self-host Docker + MCP materials |
| F12 | Xray AI Hub | https://www.getxray.app/ | Xray Cloud AI Hub / MCP Change Evaluator (closed beta noted) |
| F13 | SonarQube | https://www.sonarsource.com/products/sonarqube/ | Community free/self-host; quality gates — not full change-intelligence |
| F14 | Graphify Commercial Platform | https://docs.graphify.com/platform/quickstart | Hosted graph, MCP, reviews, connectors, pricing. Distinct from Graphify OSS. Hands-on NOT_EXECUTED. |

F14 official pages revalidated 2026-12-30:
- https://docs.graphify.com/concepts/check-impact
- https://docs.graphify.com/platform/reviews
- https://docs.graphify.com/enterprise/connectors
- https://docs.graphify.com/platform/quickstart
- https://graphify.com/pricing

Also reviewed: https://www.tricentis.com/ (SeaLights ownership / portfolio context). Additional 2026-12-30 sources: https://docs.teamscale.com/reference/test-gap-analysis/ ; https://sealights-docs.tricentis.com/test-optimization/how-it-works ; https://www.getxray.app/xrays-ai-capabilities/ ; https://www.castsoftware.com/imaging/capabilities.

## SeaLights (F8) integrity fix

| Item | Result |
|---|---|
| Previous | `tricentis.com` SeaLights marketing URL → HTTP 404; status inconclusive |
| Updated | Official Tricentis documentation URLs used for evidence |
| Availability | SeaLights documented as Tricentis SaaS capability (not independently marketed at former URL) |
| Self-hosted | `VERIFIED_UNSUPPORTED` per Tricentis SeaLights SaaS positioning in reviewed docs |
| Test impact | `VERIFIED_PARTIAL` for automated/manual test impact via SeaLights integration docs |

## UNKNOWN coverage

| Scope | Previous | Updated |
|---|---|---|
| F1–F10 (2026-12-15 historical) | 158 / 230 (68.7%) | 151 / 230 (65.7%) |
| F1–F13 (2026-12-15 historical) | — | 191 / 299 (63.9%) |
| F1–F10 (2026-12-30 current) | — | 65 / 230 (28.3%) |
| F1–F13 (2026-12-30 current) | — | 76 / 299 (25.4%) |
| F1–F14 (2026-12-30 current) | — | 84 / 322 (26.1%) |

Like-for-like F1–F10 improvement: −7 UNKNOWN cells (−3.0 pp). Remaining UNKNOWN retained where reliable evidence is unavailable (not forced to unsupported).

## Execution status

| Configs | Status |
|---|---|
| F1, F3, F4, F5, F11, F12 (hands-on priority) | `blocked_no_access` — access not completed |
| F2, F6–F7, F9, F13 | `documentation_only` |
| F8 | Docs resolved; still no hands-on tenant |
| F10 | `not_applicable_future` |
| F14 | `documentation_only` — hands-on `NOT_EXECUTED`; performance `INCONCLUSIVE` |

## Files

- `capability_taxonomy.json`
- `feature_matrix.json`
- `business_objective_matrix.json`
- `market_presence_matrix.json`
- `customer_matrix.json`
- `pricing_matrix.json`
- `adoption_matrix.json`
- `distribution_matrix.json`
- `market_entry_matrix.json`
- `market_entry_recommendations.json`
- `COMPETITIVE_INTELLIGENCE_REPORT.md`
