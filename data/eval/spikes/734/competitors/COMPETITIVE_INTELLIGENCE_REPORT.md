# Competitive & Market Intelligence Report — #734 Config F

**Verification date:** 2026-12-30  
**Measured benchmarks:** not executed (documentation-only pass)  
**Competitors:** F1–F14 (F1–F10 preserved; F11 CAST Imaging, F12 Xray AI Hub, F13 SonarQube, F14 Graphify Commercial added). Graphify Open Source is a separate evaluated tool, not F14.

## UNKNOWN coverage

| Scope | Previous | Updated |
|---|---|---|
| F1–F10 (2026-12-15 historical) | 158 / 230 (68.7%) | 151 / 230 (65.7%) |
| F1–F13 (2026-12-15 historical) | — | 191 / 299 (63.9%) |
| F1–F10 (2026-12-30 current) | — | 65 / 230 (28.3%) |
| F1–F13 (2026-12-30 current) | — | 76 / 299 (25.4%) |
| F1–F14 (2026-12-30 current) | — | 84 / 322 (26.1%) |

## Evidence integrity

| Finding | Previous | Updated |
|---|---|---|
| SeaLights source | Marketing URL HTTP 404 / inconclusive | Tricentis docs (`docs.tricentis.com` … `sealights*`); SaaS under Tricentis |
| Verification date | `2026-03-15` (erroneous) | `2026-12-15` |
| F1 vendor independence | Revalidated | `VERIFIED_UNSUPPORTED` (Atlassian-centric graph / Cloud constraints) |
| F1 self-hosted | Revalidated | `VERIFIED_PARTIAL` (DC→Cloud Teamwork Graph / Rovo connectors materials) |

## Geographic presence (documentation)

| Market | Strongest verified signals |
|---|---|
| Germany | F3 (itemis) and F4 (Teamscale) named automotive/industrial customers |
| EU | F3/F4 customers; F11 CAST EU case references; Atlassian/Tricentis/SonarSource offices or partners |
| Egypt / Saudi Arabia / UAE / Other GCC / Other MENA | Predominantly `UNKNOWN` — no reliable named local customer evidence in this pass |

Partner offices and marketplace listings are **not** treated as customer adoption.

## Customer intelligence (named, paid_usage=confirmed via case studies)

| Company | Country | Industry | Competitor |
|---|---|---|---|
| BMW Group | Germany | Automotive | F4 Teamscale |
| MAN Truck & Bus | Germany | Automotive | F4 Teamscale |
| Knorr-Bremse | Germany | Automotive | F3 itemis ANALYZE |
| KOSTAL | Germany | Automotive | F3 itemis ANALYZE |
| I.G. Bauerhin GmbH | Germany | Automotive | F3 itemis ANALYZE |
| DENSO | Japan | Automotive | F3 itemis ANALYZE |
| Atos (EU service centers) | France | Enterprise Software | F11 CAST Imaging |
| Accenture client — European Financial Services (anonymized) | EU | Fintech | F11 CAST Imaging |
| European energy provider (anonymized via Persistent) | EU | Enterprise Software | F11 CAST Imaging |

No verified Egypt / KSA named customers in this pass. SonarSource (F13) lists a UAE office on its contact page (`VERIFIED_OFFICE_OR_PARTNER`); that is not a named-customer claim. Complementary (not replacement) hypothesis for DE automotive buyers of F3/F4: vendor-independent planning-time change intelligence — WTP remains `#725`/`#343`.

## Pricing (evidence tiers)

Published list / community / quote-only / SaaS tiers recorded per competitor in `pricing_matrix.json`. No invented enterprise contract values. Notable: SonarQube Community free/self-host; Xray via Atlassian Marketplace (getxray.app/pricing 404); Teamscale published EUR list on teamscale.com/pricing; CodeScene published EUR plans; CAST/itemis quote-led enterprise.

## Adoption & distribution

Documented deployment, marketplace, and sales-model signals in `adoption_matrix.json` / `distribution_matrix.json`. All `measured=false`. No invented setup-time estimates.

## Hands-on benchmarks

| Config | Status | Blocker |
|---|---|---|
| F1, F3, F4, F5, F11, F12 | blocked_no_access | Product/tenant access not completed |
| F8 | docs resolved; no tenant | Tricentis SeaLights SaaS credentials |
| F10 | not_applicable_future | DB-impact GT not approved |
| A–E | preserved | Unchanged |

## Market-entry opportunity classes

| Opportunity | Class |
|---|---|
| Vendor-independent Change Intelligence | PROMISING_HYPOTHESIS |
| Self-hosted and BYOK Change Intelligence | PROMISING_HYPOTHESIS |
| Jira Story Change Risk Reviewer | PROMISING_HYPOTHESIS |
| Xray Manual and Automated Test Impact | PROMISING_HYPOTHESIS |
| Planning-time BR Conflict Detection | CROWDED_MARKET |
| Cross-team API Change Impact | CROWDED_MARKET |
| Automatic Cross-source Traceability | CROWDED_MARKET |
| Superseded Requirements / Obsolete Functionality | INSUFFICIENT_EVIDENCE |

UNKNOWN competitor cells are **not** treated as verified Kernector advantages.

## Remaining gaps

- Hands-on F1/F3/F4/F5/F11/F12 execution
- MENA named-customer and commercial-spend evidence
- Verified actual customer spend (beyond case-study confirmation)
- Atlas (F10) after DB scenario + GT approval
- WTP validation in `#725` / `#343`
