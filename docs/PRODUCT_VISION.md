# Kernector — Product Vision

**Status:** Proposed for product-owner approval  
**Scope:** Long-term product direction, first commercial product, and strategic decision criteria  
**Repository:** https://github.com/mahmoudazaid/Kernector  
**Target location:** `docs/PRODUCT_VISION.md`

## 1. Vision

Kernector is a **domain-agnostic Project Intelligence Platform**. It turns information from organizational systems into governed, evidence-backed context and capabilities that humans and AI agents can use across domains.

The shared foundation (ingestion, retrieval, relationships, provenance, evaluation, security, and agent integration) is necessary infrastructure. **It is not the sellable product on its own.** The first market product is Software Delivery Intelligence; the first commercial product is **planning-time Change Impact & Risk Intelligence**.

## 2. Mission

Help engineering organizations **detect and warn before code** when a proposed API change will break another team's code, tests, or docs — with file-level evidence — while keeping source code inside the customer's boundary.

Reuse the shared foundation so future domains do not rebuild ingestion, retrieval, provenance, governance, and agent integration from scratch. Complement external AI agents rather than replacing them.

## 3. Who It Serves and Customer Value

**Buyers:** Heads of Engineering, Platform Engineering Leads, and Engineering Managers.

**Entry use case — cross-team API change impact:** Team 1 changes an API contract; Kernector shows which of Team 2's code, tests, and docs break, with file-level evidence, before the change is coded or merged.

- Business-requirement impact is **not** the entry use case (there is no business-capability model in the code today).
- Teams that consume vendor APIs (Shopify, Amazon, and similar) are a **next segment**, only if customer validation (V1) shows that pain.

Customer value for the first product:

- Warn consumer teams before a breaking producer change ships.
- Deliver findings into Jira and over MCP so Kernector works beside existing tools.
- Keep code and model keys self-hosted (bring your own keys).
- Measure precision on a gold set before claiming the product works.

## 4. Shared Foundation — Reusable Infrastructure

These are **platform-level capability objectives**, not claims that every capability is already implemented:

| Foundation capability | Reusable outcome |
| --- | --- |
| Ingestion and normalization | Connect heterogeneous providers and normalize content into generic evidence/document contracts. |
| Knowledge storage and retrieval | Catalog, index, search, and retrieve authorized content through replaceable storage and retrieval adapters. |
| Relationships and context | Represent and retrieve evidence-backed relationships; assemble bounded, task-relevant context without hardcoding an industry vocabulary. |
| Evidence quality and provenance | Preserve source identity, citations, revisions, freshness, uncertainty, and meaningful conflict signals. |
| Evaluation and observability | Evaluate retrieval/context quality, trace relevant operations, and expose measured quality and cost without embedding vendor-specific frameworks in core contracts. |
| Security and governance | Enforce trusted workspace and resource scopes, permission policies, isolation, credential handling, and appropriate human approval. |
| Interoperability | Provide governed capabilities through MCP, REST, and other justified interfaces so external agents can use their own reasoning models. |
| Domain extensibility | Support independently defined pack vocabulary, matching rules, context policies, tools, prompts, and evaluations while preserving shared contracts. |

**Domain neutrality remains an acceptance condition** for the shared core. Software Delivery concepts must not become universal requirements of the foundation.

## 5. Domain Pack Model

A domain pack supplies **meaning and specialized behavior**; the shared foundation supplies reusable infrastructure and governance. Software Delivery is the **first pack and proving ground**, not proof that every future pack must ship in MVP or Commercial.

Additional packs (CRM, support, analytics, and others) require validated customer need, #671 architecture fitness for the commercial product, and separate approval. Speculative packs (#672) stay deferred.

## 6. Strategic Pillars

| Pillar | Intended outcome |
| --- | --- |
| **Commercial wedge first** | Ship one measured producer-to-consumer API impact workflow before broadening the surface. |
| **Own correlation, provenance, and governance** | Kernector owns matching, citations, permissions, and write-back; integrate external evidence sources behind ports. |
| **Trusted context** | Deliver scoped evidence with citations and explicit uncertainty. |
| **Relationship-aware change intelligence** | Compare proposed contract changes with consumer evidence and warn before coding or merging. |
| **Agent interoperability** | Expose findings through MCP and REST without forcing Kernector's reasoning stack on external agents. |
| **Self-hosted commercial model** | Sell self-hosted installs with customer-owned model keys; do not require multi-tenant SaaS for the Commercial release. |
| **Measured extensibility** | Add formats, connectors, and packs only when pilots ask and architecture reviews support them. |

## 7. Product Boundaries and Non-goals

Kernector is **not** an SDLC-only platform, coding IDE, replacement for Claude Code or Cursor, general-purpose agent runtime, Jira Planner replacement, or mandatory replacement for established MCP and domain tools.

- Own correlation, provenance, and governance. Integrate oasdiff first (MVP). Evaluate Graphify vs local matchers vs Sourcegraph in an early MVP time-boxed spike (#608); adopt an adapter (#731) only on explicit GO plus ADR.
- Keep and maintain the existing GitHub, Jira, and Google Drive sync and the hybrid RAG pipeline; **add no new RAG features in MVP**.
- Do **not** build new ingestion for Confluence, Sentry, or Vercel; audio/video transcription; image extraction; or proprietary code graphs. When a design partner needs one, consume Graphify or Sourcegraph through a port.
- Do not build Atlassian-style plan breakdown, spec generation, or generic "context for agents" as the wedge. Defer generic project-aware chat, Test Design, and MCP surfaces that do not enable the first impact report.
- Do not promise a universal Pack SDK or cross-domain packs before #671 and customer validation support them.
- Say **detect and warn before code**, not "prevent".

## 8. Architecture and Extension Principles

- Follow **ADR 0001**, **ADR 0011**, **ADR 0015**, and **ADR 0017**.
- Keep provider- and domain-specific types behind pack or adapter boundaries.
- Prefer ports for contract-change sources, code-usage evidence, vector stores, and lexical indexes.
- Keep scope enforcement grounded in trusted server context; fail closed.
- Treat missing or stale evidence as uncertainty, not permission to act.
- Draft ADR decisions before implementing ADR 0017 §1 triggers (oasdiff adoption, Graphify/Sourcegraph adapters, cross-project API links, Azure DevOps connectors, Chroma → pgvector). Until an approved ADR amends or supersedes ADR 0015, workspace-scoped Chroma and lexical retrieval remain binding.

## 9. First Market Product — Change Impact & Risk Intelligence

Software Delivery Intelligence is the first market. The first commercial product is planning-time **Change Impact & Risk Intelligence**, centered on cross-team API change impact.

It should demonstrate:

- Contract revisions classified with an integrated contract-diff tool (oasdiff behind a port).
- Producer and consumer roles on components in one shared Kernector project per API.
- Consumer code, tests, and docs matched to API fields, with file-level evidence.
- Consumer warnings in Jira and over MCP.
- Measured precision on a gold set of past producer changes that broke a consumer.

Warnings remain evidence-backed and advisory. Hypothetical proposed changes and real contract diffs must remain distinct in reports. Advanced code structural evidence should reuse Graphify or Sourcegraph when the #608 decision rules support it — not a new in-house graph product.

**Proof obligation:** the impact path must exercise reusable foundation contracts. When an implementation embeds SDLC assumptions into generic layers, record an architectural gap rather than redefine the platform as SDLC-only.

## 10. Expansion Strategy and Gates

1. **MVP (Sprints 08–13, exit 22 January 2027):** Ship a first usable producer→consumer impact report by Sprint 10 (field-level + code evidence + uncertainty labels) on a two-repository fixture. Run the #608 Graphify evaluation early as a non-blocking candidate; MVP proceeds on Kernector matchers if the spike is NO-GO. Start problem interviews during Sprints 08–10 (#725). Measure toward #715 from the first slice; pass precision gate, #671 commercial-architecture fitness, and #343 by Sprint 13. Preserve hybrid RAG; no new RAG features.
2. **Customer validation — V1 (24 January–26 February 2027, Sprints 14–18):** Validate with real customers after the MVP is robust. Record a go/no-go on 26 February 2027 against the thresholds on [#725](https://github.com/mahmoudazaid/Kernector/issues/725).
3. **Commercial (same window as V1):** Pull #731 into an earlier MVP sprint only if #608 returns GO; otherwise keep code-usage adapters Commercial. More contract formats only as pilots ask. PostgreSQL + pgvector for commercial multi-instance readiness conflicts with Accepted ADR 0015 (workspace-scoped Chroma and lexical retrieval), so it starts only after an approved ADR amends or supersedes ADR 0015; until then ADR 0015 stays binding.
4. **Full Release (Sprint 19, 5 March 2027):** Harden for pilots, or stop, depending on V1.
5. **After Full Release — #672:** Additional packs and broader extension mechanisms only with evidence and approved architecture changes.

## 11. Competitive and Integration Strategy

### Atlassian (Jira Planner and Teamwork Graph)

Planner has been in Early Access since 4 September 2026 and needs Jira Cloud, Rovo, and Confluence. Atlassian will win spec generation, plan breakdown, and generic "context for agents" in Jira Cloud shops — **do not build those**.

Differentiate on:

1. Contract-level evidence: a field-level change mapped to consumer call sites, with measured precision.
2. Code stays inside the customer's boundary: self-hosted, bring your own model keys.
3. Teams not on Jira, or on a mix. Atlassian's Azure DevOps connector indexes repositories only.
4. Consumers of vendor APIs.

Deliver findings into Jira and over MCP so Kernector works beside Atlassian. Narrow the target segments if Atlassian ships schema-aware consumer impact (Atlassian has owned Optic, an OpenAPI breaking-change tool, since April 2024).

### Graphify (supplier and possible competitor)

Graphify's open-source CLI builds a code graph and can ingest PDFs, images, audio, and video. Its hosted service is adding Jira, Confluence, Sentry, Google Drive, and Vercel connectors (early access as of 2026-12-14).

With Atlassian, that makes two well-distributed players covering the broad "connect everything into a graph" story. Kernector's edge is what neither has shown: contract-level diffs, a producer/consumer team model, a warning from a Jira story before code exists, measured precision, and a notice written back into Jira — all self-hosted.

Keep Graphify (and Sourcegraph) behind a code-usage port. Evaluate #608 during early MVP (before duplicate custom code-usage decisions). The spike is non-blocking for the vertical slice: NO-GO does not delay the first impact report. Adopt an adapter only on explicit GO with a new ADR (ADR 0017 §1), using declared / schema-supported / runtime-verified evidence tiers (§4.1). Do **not** replace Kernector's built GitHub, Jira, or Google Drive sync or its RAG pipeline based on #608 alone.

## 12. Release Direction

Roadmap convention: **Sprint 08–13 (MVP)**, **Sprint 14–18 (Commercial)**, **Sprint 19 (Full Release)**, and **Deferred**.

- **MVP (exit Friday 22 January 2027):** First usable impact report by Sprint 10; #608 Graphify evaluation early and non-blocking; problem interviews start in Sprints 08–10 (#725); precision of at least 70% on the #371 gold set by Sprint 13; #671 passed; #343 usability focused on the impact workflow; no P0 or P1 bug open (the V1 entry gate in #725).
- **Commercial (exit Friday 26 February 2027):** Validate with real customers (V1) and obtain a paid pilot or letter of intent. #731 only if not pulled earlier on spike GO; more contract formats only as pilots ask.
- **Full Release (Friday 5 March 2027):** Harden for the pilots, or stop, depending on V1's decision.
- **Deferred:** Speculative packs (#672), hosted multi-tenant billing, work-item creation product, generic chat/Test Design/MCP surfaces that do not enable the first report, and other non-wedge work until V1 decides.

Exact issue scheduling belongs in the live GitHub roadmap.

## 13. Success Measures

Replace foundation-heavy vanity metrics with the commercial outcomes V1 measures:

| Criterion | Go threshold |
| --- | --- |
| Problem pain | At least 8 of 20 engineering or QA leads rate cross-team API breakage 4 or 5 out of 5 and describe an incident from the last six months. |
| Precision in the field | At least 70% of findings rated correct by partners. |
| Value per change | At least one producer change in five yields a finding the consumer team says it needed before coding. |
| Active use | At least 3 partners installed with at least two connected repos each; at least 2 using it weekly through Sprints 15–18. |
| Time to first value | Self-hosted install to the first cross-team report within one working day. |
| Willingness to pay | At least one paid pilot or signed letter of intent at $500 a month or more. |

MVP entry to V1 also requires #715 (at least 70% of predicted consumer impacts correct and at least 50% of known breakages found on the #371 gold set of at least 30 cases), #671 passed, and #343 complete.

Foundation health (permission correctness, isolation, citation integrity, cost) remains necessary but is not the commercial go/no-go scorecard.

## 14. Investment and Prioritization Gate

Every proposed feature, connector, or pack must document:

- The customer problem and whether it strengthens the API impact wedge or V1 learning.
- Whether it belongs in the shared foundation, an adapter, or the Software Delivery pack.
- Existing alternatives and build-vs-integrate choice.
- ADR fit, security/isolation requirements, and dependencies.
- Evaluation approach and objective decision criteria.

Prefer work that **ships the measured impact path and supports V1**. Defer Atlassian-overlapping decision memory, speculative packs, hosted SaaS billing, and polish UI until after a V1 go.

## 15. Governance

Review strategic alignment before every new milestone and after material market or architectural changes. The product owner approves material changes to this vision; milestone reviews can recommend changes but must not silently amend the vision, accepted ADRs, or release commitments.

Until approved, this document is a **proposed direction** and should not be represented as an accepted architectural decision or as authorization to implement #672.

## References

- [Kernector repository](https://github.com/mahmoudazaid/Kernector)
- [GitHub Project](https://github.com/users/mahmoudazaid/projects/16/views/4)
- [Milestones](https://github.com/mahmoudazaid/Kernector/milestones)
- [ADR 0001 — Domain-agnostic knowledge foundation](https://github.com/mahmoudazaid/Kernector/blob/main/docs/adr/0001-domain-agnostic-knowledge-foundation.md)
- [ADR 0011 — Project intelligence foundation](https://github.com/mahmoudazaid/Kernector/blob/main/docs/adr/0011-project-intelligence-foundation.md)
- [ADR 0015 — Workspace-scoped Chroma and lexical retrieval](https://github.com/mahmoudazaid/Kernector/blob/main/docs/adr/0015-workspace-scoped-vector-lexical.md)
- [ADR 0017 — Architecture governance and extension standards](https://github.com/mahmoudazaid/Kernector/blob/main/docs/adr/0017-architecture-governance-and-extension-standards.md)
- [#555 — Proactive change compatibility](https://github.com/mahmoudazaid/Kernector/issues/555)
- [#608 — Graphify spike](https://github.com/mahmoudazaid/Kernector/issues/608)
- [#671 — Architecture Review: Domain Pack Extensibility](https://github.com/mahmoudazaid/Kernector/issues/671)
- [#672 — Extensible Domain Packs & External AI Agent Integration](https://github.com/mahmoudazaid/Kernector/issues/672)
- [#725 — Validate cross-team change impact with real customers](https://github.com/mahmoudazaid/Kernector/issues/725)
