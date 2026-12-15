# Kernector — Product Vision

**Status:** Proposed for product-owner approval  
**Scope:** Long-term product direction, first commercial market, first commercial use case, and strategic decision criteria  
**Repository:** https://github.com/mahmoudazaid/Kernector  
**Target location:** `docs/PRODUCT_VISION.md`  
**Last realigned:** 2026-12-15 (commercial roadmap realignment)

## 1. Vision

Kernector is a **domain-agnostic Project Intelligence Platform**. It turns information from organizational systems into governed, evidence-backed context and capabilities that humans and AI agents can use across domains.

The shared foundation (ingestion, retrieval, relationships, provenance, evaluation, security, and agent integration) is necessary infrastructure. **It is not the sellable product on its own.**

**Long-term vision:** Project Intelligence Platform across domains.  
**First commercial market:** Software Delivery.  
**First commercial use case:** Cross-team and cross-source **Change Impact Analysis**.  
**Initial entry point:** Producer-to-Consumer **API Change Impact**.

API Change Impact is the wedge, **not** the permanent boundary of the product. Broader change-impact surfaces (requirements, tests, docs, teams) expand only when technical and commercial evidence support them.

## 2. Mission

Help multi-team software delivery organizations **detect and warn before code** when a proposed change will break another team's APIs, code, tests, or docs — with verifiable evidence — while keeping source code and model keys inside the customer's boundary.

Reuse the shared foundation so future domains do not rebuild ingestion, retrieval, provenance, governance, and agent integration from scratch. Complement external AI agents rather than replacing them.

## 3. Who It Serves and Customer Value

**Target users / buyers:** Engineering Leads, Platform Architects, QA Leads, and multi-team software delivery organizations (Heads of Engineering and Platform Engineering as economic buyers).

**Entry use case — producer-to-consumer API change impact:** A producer team changes an API contract; Kernector shows which consumer repositories, teams, requirements, code, and tests are affected, with evidence links, confidence, uncertainty, and limitations — before the change is coded or merged.

**Differentiation:** Connecting **business requirements, APIs, source code, tests, documentation, and responsible teams** using **verifiable evidence** — not speculative graph marketing or generic “context for agents.”

Customer value for the first product:

- Warn consumer teams before a breaking producer change ships.
- Deliver findings into Jira and over MCP so Kernector works beside existing tools.
- Keep code and model keys self-hosted (bring your own keys).
- Measure recall, precision, evidence correctness, and cost before claiming the product works.

Business-requirement impact is a **later PoC** (Sprint 13), not the entry wedge. Vendor-API consumers (Shopify, Amazon, and similar) are a **next segment** only if customer validation shows that pain.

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

Additional packs (CRM, support, analytics, and others) require validated customer need, architecture fitness for the commercial product, and separate approval. Speculative packs (#672) stay deferred until market validation.

## 6. Strategic Pillars

| Pillar | Intended outcome |
| --- | --- |
| **Commercial wedge first** | Ship one measured producer-to-consumer API impact workflow before broadening the surface. |
| **Own correlation, provenance, and governance** | Kernector owns matching, citations, permissions, and write-back; integrate external evidence sources behind ports. |
| **Trusted context** | Deliver scoped evidence with citations and explicit uncertainty. |
| **Deterministic-first analysis** | Prefer deterministic contract comparison and explicit uncertainty over opaque AI-only claims. |
| **Relationship-aware change intelligence** | Compare proposed contract changes with consumer evidence and warn before coding or merging. |
| **Agent interoperability** | Expose findings through MCP and REST without forcing Kernector's reasoning stack on external agents. |
| **Self-hosted / BYOK first** | Sell self-hosted installs with customer-owned model keys; managed single-tenant next; multi-tenant SaaS only after market validation. |
| **Provider independence** | Keep oasdiff and other tools behind provider-agnostic ports (ADR 0017). |
| **Measured extensibility** | Add formats, connectors, and packs only when pilots ask and architecture reviews support them. |

## 7. Product Boundaries and Non-goals

Kernector is **not** an SDLC-only platform, coding IDE, replacement for Claude Code or Cursor, general-purpose agent runtime, Jira Planner replacement, or mandatory replacement for established MCP and domain tools.

- Own correlation, provenance, and governance. Integrate oasdiff first (MVP) behind the existing provider-agnostic contract-change interface. Evaluate Graphify vs local matchers vs Sourcegraph in an early MVP time-boxed spike (#608); adopt an adapter (#731) only on explicit GO plus ADR, justified by benchmark evidence (#734).
- Keep and maintain the existing GitHub, Jira, and Google Drive sync and the hybrid RAG pipeline; **add no new RAG features in MVP**.
- Do **not** build new ingestion for Confluence, Sentry, or Vercel; audio/video transcription; image extraction; or proprietary code graphs. When a design partner needs one, consume Graphify or Sourcegraph through a port.
- Do not build Atlassian-style plan breakdown, spec generation, or generic "context for agents" as the wedge. Defer generic project-aware chat, Test Design, and MCP surfaces that do not enable the first impact report.
- Do not promise a universal Pack SDK or cross-domain packs before architecture review and customer validation support them.
- Do not assume the hybrid (oasdiff + AI + cross-source evidence) approach is superior before obtaining benchmark evidence (#734).
- Say **detect and warn before code**, not "prevent".

## 8. Architecture and Extension Principles

- Follow **ADR 0001**, **ADR 0011**, **ADR 0015**, and **ADR 0017**.
- Keep provider- and domain-specific types behind pack or adapter boundaries.
- Prefer ports for contract-change sources, code-usage evidence, vector stores, and lexical indexes.
- Keep scope enforcement grounded in trusted server context; fail closed.
- Treat missing or stale evidence as uncertainty, not permission to act.
- Draft ADR decisions before implementing ADR 0017 §1 triggers (oasdiff adoption, Graphify/Sourcegraph adapters, cross-project API links, Azure DevOps connectors, Chroma → pgvector). Until an approved ADR amends or supersedes ADR 0015, workspace-scoped Chroma and lexical retrieval remain binding.

## 9. First Market Product — Cross-source Change Impact Intelligence

Software Delivery is the first commercial market. The first commercial product is a **Cross-source Change Impact Intelligence** capability, starting with producer-to-consumer API Change Impact.

It should demonstrate:

- Contract revisions classified with an integrated contract-diff tool (oasdiff behind a port).
- Producer and consumer roles on components in one shared Kernector project per API.
- Consumer code, tests, and docs matched to API fields, with file-level evidence.
- A shareable impact report (UI + Jira / collaboration channels) with confidence, uncertainty, and limitations.
- Consumer warnings in Jira and over MCP.
- Measured recall, precision, evidence correctness, consistency, latency, and LLM cost on a gold set.

Warnings remain evidence-backed and advisory. Hypothetical proposed changes and real contract diffs must remain distinct in reports. Advanced code structural evidence should reuse Graphify or Sourcegraph when #608 / #734 decision rules support it — not a new in-house graph product.

**Proof obligation:** the impact path must exercise reusable foundation contracts. When an implementation embeds SDLC assumptions into generic layers, record an architectural gap rather than redefine the platform as SDLC-only.

## 10. Expansion Strategy and Gates

1. **MVP (Sprints 08–13, exit Friday 22 January 2027):** Deliver the first usable Change Impact product; prove technical accuracy; validate customer demand; preserve Self-hosted and BYOK.
   - Sprint 08: Contract-change foundation (#735→#738), #608 Graphify evaluation (non-blocking), early #734 benchmark configs, #725 customer discovery start.
   - Sprint 09: Field extraction, producer/consumer identification, consumer impact matching (#727–#729).
   - Sprint 09–10: #731 only if benchmark evidence justifies pulling a minimal code-usage adapter into MVP; otherwise keep Commercial.
   - Sprint 10: First usable evidence-backed impact report (#712, #371, Impact Report UI).
   - Sprint 11: Cross-source Xray test impact, Jira notifications (#730), MCP integration (#714).
   - Sprint 12: Accuracy validation (#715), pilots (#343 / #725), simplified onboarding.
   - Sprint 13: Business Requirement Impact PoC + **commercial decision gate** (technical GO and commercial GO are separate).
2. **Commercial (Sprints 14–18, exit Friday 26 February 2027):** Production hardening; PostgreSQL / pgvector only after ADR amends or supersedes ADR 0015; background processing and change triggers; enterprise security and administration; managed single-tenant; improvements justified by customer feedback. Do **not** automatically introduce multi-tenant SaaS.
3. **Full Release (Sprint 19, Friday 5 March 2027):** Complete the validated commercial scope. Remaining capabilities only when supported by customer demand.
4. **After Full Release:** Additional domain packs (#672) and multi-tenant SaaS (#522 / #523 / #537) only with evidence and approved architecture changes.

## 11. Competitive and Integration Strategy

### Atlassian (Jira Planner and Teamwork Graph)

Planner has been in Early Access since 4 September 2026 and needs Jira Cloud, Rovo, and Confluence. Atlassian will win spec generation, plan breakdown, and generic "context for agents" in Jira Cloud shops — **do not build those**.

Differentiate on:

1. Contract-level and cross-source evidence: a field-level change mapped to consumer call sites, tests, docs, and teams, with measured precision and recall.
2. Code stays inside the customer's boundary: self-hosted, bring your own model keys.
3. Teams not on Jira, or on a mix. Atlassian's Azure DevOps connector indexes repositories only.
4. Consumers of vendor APIs.

Deliver findings into Jira and over MCP so Kernector works beside Atlassian. Narrow the target segments if Atlassian ships schema-aware consumer impact (Atlassian has owned Optic, an OpenAPI breaking-change tool, since April 2024).

### Graphify (supplier and possible competitor)

Graphify's open-source CLI builds a code graph and can ingest PDFs, images, audio, and video. Its hosted service is adding Jira, Confluence, Sentry, Google Drive, and Vercel connectors (early access as of 2026-12-14).

With Atlassian, that makes two well-distributed players covering the broad "connect everything into a graph" story. Kernector's edge is what neither has shown: contract-level diffs, a producer/consumer team model, a warning from a Jira story before code exists, measured accuracy, and a notice written back into Jira — all self-hosted.

Keep Graphify (and Sourcegraph) behind a code-usage port. Evaluate #608 during early MVP. The spike is non-blocking for the vertical slice: NO-GO does not delay the first impact report. Adopt an adapter only on explicit GO with a new ADR (ADR 0017 §1), using declared / schema-supported / runtime-verified evidence tiers (§4.1). Do **not** replace Kernector's built GitHub, Jira, or Google Drive sync or its RAG pipeline based on #608 alone.

### oasdiff

Use [oasdiff](https://github.com/oasdiff/oasdiff) as the first contract-diff engine **behind the provider-agnostic port**. Do not hard-wire product semantics to oasdiff types.

## 12. Release Direction

Roadmap convention: **Sprint 08–13 (MVP)**, **Sprint 14–18 (Commercial)**, **Sprint 19 (Full Release)**, and **Deferred** (no sprint milestone).

- **MVP:** First usable impact report by Sprint 10; technical validation (#734 / #715); customer discovery from Sprint 08 and pilots by Sprint 12; commercial decision gate in Sprint 13.
- **Commercial:** Harden for paying pilots; managed single-tenant; Postgres/pgvector only with ADR change; no multi-tenant SaaS by default.
- **Full Release:** Validated commercial scope only.
- **Deferred:** Speculative packs (#672), hosted multi-tenant billing (#522 / #523 / #537), work-item creation product, generic chat/Test Design/MCP surfaces that do not enable the first report, and other non-wedge work until commercial validation decides.

Exact issue scheduling belongs in the live GitHub roadmap.

## 13. Success Measures

Treat **technical GO** and **commercial GO** as separate decisions. Do not classify hypothetical interest as confirmed willingness to pay.

### MVP technical validation (proposed minima; preserve any existing stricter approved thresholds)

| Metric | Proposed target | Measurement notes |
| --- | --- | --- |
| API Breaking Change Recall | ≥95% | Gold set of known breaking revisions (#371 / #715); evaluate contract detection separately from impact matching. |
| Consumer Impact Recall | ≥90% | Known consumer breakages found with file-level or test-level evidence. |
| Impact Precision | ≥90% | Predicted impacts rated correct / total predicted. |
| Evidence traceability | 100% | Every finding cites source identity; unsupported/uncertain outcomes labeled explicitly. |
| Impact analysis time reduction | ≥50% | Timed vs baseline manual review on the same fixture. |

Also measure false negatives/positives, result consistency, execution time, LLM token consumption and cost, and unsupported/uncertain rates (#734).

### Commercial validation (MVP exit / decision gate)

| Metric | Proposed target |
| --- | --- |
| Customer interviews | ≥10 |
| Real pilot teams | ≥5 |
| Customers with credible willingness to pay | ≥2 (paid pilot, signed LOI, or equivalent — not verbal interest alone) |

### Field / V1 commercial scorecard (Sprints 14–18)

| Criterion | Go threshold |
| --- | --- |
| Problem pain | At least 8 of 20 engineering or QA leads rate cross-team API breakage 4 or 5 out of 5 and describe an incident from the last six months. |
| Precision in the field | At least 70% of findings rated correct by partners (stricter MVP lab precision above still applies for technical GO). |
| Value per change | At least one producer change in five yields a finding the consumer team says it needed before coding. |
| Active use | At least 3 partners installed with at least two connected repos each; at least 2 using it weekly through Sprints 15–18. |
| Time to first value | Self-hosted install to the first cross-team report within one working day. |
| Willingness to pay | At least one paid pilot or signed letter of intent at $500 a month or more. |

Foundation health (permission correctness, isolation, citation integrity, cost) remains necessary but is not the commercial go/no-go scorecard.

## 14. Investment and Prioritization Gate

Every proposed feature, connector, or pack must document:

- The customer problem and whether it strengthens the Change Impact wedge or commercial learning.
- Whether it belongs in the shared foundation, an adapter, or the Software Delivery pack.
- Existing alternatives and build-vs-integrate choice (Yagni: do not invest prematurely in additional domains).
- ADR fit, security/isolation requirements, and dependencies.
- Evaluation approach and objective decision criteria.

Prefer work that **ships the measured impact path and supports commercial validation**. Defer Atlassian-overlapping decision memory, speculative packs, hosted SaaS billing, and polish UI until after a commercial go.

## 15. Governance

Review strategic alignment before every new milestone and after material market or architectural changes. The product owner approves material changes to this vision; milestone reviews can recommend changes but must not silently amend the vision, accepted ADRs, or release commitments.

Sprint governance: assign only Stories, Tasks, Bugs, and Spikes to sprint milestones (not Epics or Features); target ~10 actionable tickets per sprint for a two-person team; prioritize demonstrable customer value; preserve valid parent-child and dependency links; do not delete tickets or discard completed work.

Until approved, this document is a **proposed direction** and should not be represented as an accepted architectural decision or as authorization to implement #672.

## References

- [Kernector repository](https://github.com/mahmoudazaid/Kernector)
- [GitHub Project](https://github.com/users/mahmoudazaid/projects/16/views/4)
- [Milestones](https://github.com/mahmoudazaid/Kernector/milestones)
- [oasdiff](https://github.com/oasdiff/oasdiff)
- [Yagni](https://martinfowler.com/bliki/Yagni.html)
- [NIST AI RMF](https://www.nist.gov/itl/ai-risk-management-framework)
- [How to talk to users (Y Combinator)](https://www.ycombinator.com/library/6g-how-to-talk-to-users)
- [ADR 0001 — Domain-agnostic knowledge foundation](https://github.com/mahmoudazaid/Kernector/blob/main/docs/adr/0001-domain-agnostic-knowledge-foundation.md)
- [ADR 0011 — Project intelligence foundation](https://github.com/mahmoudazaid/Kernector/blob/main/docs/adr/0011-project-intelligence-foundation.md)
- [ADR 0015 — Workspace-scoped Chroma and lexical retrieval](https://github.com/mahmoudazaid/Kernector/blob/main/docs/adr/0015-workspace-scoped-vector-lexical.md)
- [ADR 0017 — Architecture governance and extension standards](https://github.com/mahmoudazaid/Kernector/blob/main/docs/adr/0017-architecture-governance-and-extension-standards.md)
- [#555 — Proactive change compatibility](https://github.com/mahmoudazaid/Kernector/issues/555)
- [#608 — Graphify spike](https://github.com/mahmoudazaid/Kernector/issues/608)
- [#671 — Architecture Review: Domain Pack Extensibility](https://github.com/mahmoudazaid/Kernector/issues/671)
- [#672 — Extensible Domain Packs & External AI Agent Integration](https://github.com/mahmoudazaid/Kernector/issues/672)
- [#725 — Validate cross-team change impact with real customers](https://github.com/mahmoudazaid/Kernector/issues/725)
- [#734 — Planning-time change impact validation spike](https://github.com/mahmoudazaid/Kernector/issues/734)
