# ADR 0017: Architecture Governance and Extension Standards

## Status

Accepted — supplied baseline; proposed amendments below require explicit approval before merge.

## Context

Kernector already records significant decisions as numbered ADRs under
`docs/adr/`, enforces layering through architecture tests
(`test/architecture/`, `test/domain/test_domain_boundaries.py`), and exposes
extension seams for packs, connectors, tools, MCP, and AI providers. Those
rules are spread across [ARCHITECTURE.md](../../ARCHITECTURE.md), individual
ADRs, pack READMEs, and CI jobs. AI coding agents and human contributors have
no single mandatory gate that requires discovering applicable ADRs before
planning, implementing, or reviewing changes.
Without a governance ADR:
- New integration patterns can land without a decision record, then conflict
  with accepted boundaries (domain-agnostic core, workspace isolation, HITL).
- Extension authors invent parallel registries, provider-specific core types,
  or client-owned authorization.
- Capability claims blur “configured”, “schema says so”, and “runtime proved”.
- Architecture tests and contract suites grow unevenly; some decisions are
  enforceable and others are documentation-only with no follow-up ticket.
This ADR does **not** replace existing ADRs. It defines when ADRs are required,
how extensions must plug into shared contracts, and how compliance is checked.
It does **not** introduce new production registries, frameworks, or speculative
ports. Missing enforcement is listed as follow-up work, not invented here.
Numbering note: `0007` is already used twice
([composition pack adapters](0007-composition-pack-adapters.md) and
[retire JSON catalog](0007-retire-json-document-catalog.md)). This ADR uses
`0017` and does not renumber existing ADRs
(same rule as [ADR 0011](0011-project-intelligence-foundation.md)).

## Decision

### 1. Mandatory ADR documentation

A new or updated ADR is **required** before implementation approval when a change does any of:
\| Trigger | Examples |
\| ------- | -------- |
\| Significant architectural decision | New layer rule, persistence strategy, auth ordering, retrieval isolation |
\| Foundational capability | Project identity, permission catalog, provider model capability model |
\| Breaking contract | Removing/renaming ports, OpenAPI `/api/v1` incompatible changes, pack registration signature breaks |
\| New integration pattern | New connector family, MCP exposure model, HITL gate shape, storage backend selection policy |
ADRs remain the durable record. Tickets describe delivery; ADRs decide shape.
Every such ADR must cite the driving GitHub issue(s) and name the tests or
contract suites that will pin the decision (or explicitly mark
“documentation-only until ticket N”).

### 2. When to create, update, or skip an ADR

\| Situation | Action |
\| --------- | ------ |
\| New decision that changes platform shape, contracts, or extension rules | **New ADR** (next free four-digit number) |
\| Clarification, partial supersession, or migration sequence for an accepted decision without replacing its core intent | **Update the existing ADR** (status line notes what changed; link the issue) |
\| Full replacement of an earlier decision | **New ADR** that **supersedes** named decisions; keep the old ADR readable with a Status note pointing forward |
\| Bug fix, UI copy, test-only hardening, or implementation that already matches an accepted ADR | **No ADR** — cite the governing ADR in the ticket/PR |
\| Local refactor that only moves modules per [ADR 0008](0008-group-modules-by-concern.md) | **No ADR** |
\| Conflict with an Accepted ADR | **Stop** — do not silently diverge; open/update a ticket and get **explicit approval** to amend or supersede before coding |
Ambiguous cases default to writing or updating an ADR when the change would
alter contributor or agent guidance for future extensions.

### 3. Extension classes and standards

Extensions plug into existing seams. They must not fork core pipelines or push
domain vocabulary into `domain/` / `application/` contracts
([ADR 0001](0001-domain-agnostic-knowledge-foundation.md)).
\| Extension class | Home | Registration / contract | Agnosticism |
\| --------------- | ---- | ----------------------- | ----------- |
\| **Tools** | `packs/<pack_id>/tools/` implementing `domain.ports.Tool` | Pack `build_tools` / shared agent binding; side effects honor [ADR 0010](0010-mcp-side-effect-tools-shared-registry-hitl.md) | Domain meaning in packs; no provider SDK in core |
\| **Connectors** | `infrastructure/connectors/<provider>/` + `composition/<concern>/` | Normalize to `SourceDocument` / `SourceReference`; sync identity per [ADR 0012](0012-document-identity-fingerprints-sync-state.md) | **Provider-agnostic** core ports; provider details stay in adapters |
\| **MCP integrations** | `presentation/mcp/` + pack `build_mcp_tools` | Shared `McpToolRegistry`; allowlist ≠ approval ([ADR 0010](0010-mcp-side-effect-tools-shared-registry-hitl.md)) | **Client-agnostic** tool classes; presentation owns elicitation gate |
\| **AI Providers** | `infrastructure/` adapters + `domain/providers` ports | Composition wiring; capability evidence via provider catalog adapters | **Provider-agnostic** purposes (for example `chat`, `embedding`, `judge` where supported by the governing contract); no closed core enum of vendor ids |
\| **Domain Packs** | `packs/<pack_id>/` | Lazy enable via composition allowlist ([ADR 0007 pack adapters](0007-composition-pack-adapters.md), layout per [ADR 0008](0008-group-modules-by-concern.md)) | **Domain-agnostic** core; pack-local vocabulary |
\| **Workflows** | Pack/application policy + composition chat projection | Reuse existing intent/workflow signal paths; do not add a second agent runtime without an ADR | Pack-owned product workflows; shared HITL/error contracts |
\| **Storage Adapters** | `infrastructure/` implementing domain ports | Composition selects backend; ports stay unscoped where ADRs require composition binding ([ADR 0006](0006-workspace-scope-identity.md), [ADR 0015](0015-workspace-scoped-vector-lexical.md)) | **Framework-agnostic** ports; SQL/Chroma/etc. stay behind adapters |
\| **Notification Channels** | Not a shipped extension surface yet | Any future channel requires a **new ADR** before code; until then treat outbound notify as application-local collaborators | Must not embed channel SDKs in `domain/` |
**Framework-agnostic:** `domain` and `application` stay free of FastAPI,
LangChain/LangGraph, Next.js, and provider SDKs
([ARCHITECTURE.md](../../ARCHITECTURE.md), architecture import tests).
**Client-agnostic:** Hub, MCP, and CLI share the same tools/use cases;
presentation adapters project safe views only.

### 4. Capability discovery, registration, validation, compatibility

Reusable extension lifecycle (conceptual — implement on existing registries,
do not invent a parallel mega-registry in this ADR):
1\. **Declare** — Extension announces id, version/compatibility range, required
   collaborators, and claimed capabilities at registration time (pack
   entrypoints, connector wiring, provider descriptors).
2\. **Register** — Composition (or the owning registry) accepts the extension
   only through an explicit allowlist or settings-backed enablement.
3\. **Validate** — Reject incomplete wiring with typed errors before the
   extension is callable (pack wiring errors, schema validation, authz).
4\. **Compatibility** — Additive changes preferred; breaking registration or
   wire contracts need an ADR + migration notes + tests.
HTTP bootstrap remains `/api/v1/settings`
([ADR 0005](0005-consolidate-runtime-contract-on-settings.md)). Do **not**
revive retired `/api/v1/capabilities` under a new name without superseding
ADR 0005. Runtime “what can this deployment do?” answers come from settings,
authenticated admin/product APIs, and registry projections already in use.

#### 4.1 External tool capability governance


For new external tools, define reusable, operation-specific capability requirements rather than requiring every tool to implement every operation. Examples include metadata discovery, work item creation, update and search; domain-specific operation semantics belong to the owning pack.

- Inventory existing registries and contracts first; reuse or extend them where appropriate. Do not assume the internal MCP exposure registry is an external tool inventory or introduce a universal registry without an approved design.
- Discover external MCP tool descriptors through the authorized client using standard MCP discovery; Kernector must not assume access to the client's other servers or credentials.
- Map discovered schemas to operation semantics using explicit mappings where automatic inference is insufficient; unknown mappings fail closed.
- Record tool/server/client identity and versions, operation, provenance, scope, evidence, completeness, verification time and failure reason. Separate evidence strength from availability and probe outcome; distinguish unsupported, unknown, untested and blocked.
- Revalidate when schemas, versions, destination, authorization or relevant configuration change; stale evidence cannot satisfy a verification gate.
- Reuse operation-specific verification fixtures and contract suites for future integrations, including negative cases; live probes require authorized targets and safe execution controls.
- Client-supplied metadata and execution reports are untrusted inputs, not independent proof. Approval, authorization and execution verification are separate gates.

[#649](https://github.com/mahmoudazaid/Kernector/issues/649) owns research, ADR and isolated PoC for this pattern, including onboarding another tool and identifying follow-up implementation work. Production registry design and enforcement remain pending the resulting ADR and approved implementation tickets; this section does not authorize production changes.

### 5. Declared vs schema-supported vs runtime-verified capabilities

Every capability claim must be classified. Callers and defaults must not treat
weaker evidence as stronger.
\| Tier | Meaning | Examples in tree today |
\| ---- | ------- | ---------------------- |
\| **Declared** | Extension or config asserts a capability without proof | Pack README says a tool exists; settings flag enables a feature |
\| **Schema-supported** | External/provider schema or catalog enumerates the capability | OpenRouter/model catalog fields; Jira/Xray createmeta / project settings |
\| **Runtime-verified** | Successful behavior observed under a documented scope and recorded with provenance; client-reported observations remain distinguishable from independent verification | `CapabilityStatus="verified"` on provider model descriptors; probe/refresh stamped verification |
Rules:
- Defaults and eligibility that require proof must demand **runtime-verified**
  (or documented equivalent) evidence — see provider defaults eligibility.
- **Schema-supported** may inform UI and structural validation; it does not alone authorize
  side effects or default selection when verification is required.
- **Declared** alone is never sufficient for high-impact side effects, credential
  use, or cross-workspace operations.
- Unverified descriptors must not invent capabilities (existing provider model
  invariant).

### 6. Cross-cutting extension requirements

All extensions that execute, sync, or expose tools MUST satisfy:
\| Concern | Requirement | Governing ADRs / docs |
\| ------- | ----------- | --------------------- |
\| **Security** | Fail closed; no secrets in client payloads, logs, approval cards, or public errors | ARCHITECTURE.md safe-error rules; connector vault docs |
\| **RBAC** | Authorize through `AuthorizationPolicy` / catalog keys; no scattered `is_admin` | [ADR 0016](0016-permission-catalog-and-rbac.md) |
\| **Workspace isolation** | Trusted server-side workspace only; ports/adapters honor scope binding | [ADR 0006](0006-workspace-scope-identity.md), [ADR 0014](0014-trusted-workspace-context.md), [ADR 0015](0015-workspace-scoped-vector-lexical.md) |
\| **Credentials** | Workspace/user vault or process secrets as documented; never trust client-supplied tokens as authorization | Workspace credential docs; connector ADRs |
\| **HITL** | Side effects use shared approval policy on chat **and** MCP; allowlist ≠ approval | [ADR 0010](0010-mcp-side-effect-tools-shared-registry-hitl.md) |
\| **Error handling** | Typed domain/application errors → safe Problem Details / MCP wire codes; no raw provider bodies | ARCHITECTURE.md; source contract harnesses |
\| **Idempotency** | Document duplicate behaviour; approval is **not** idempotency ([ADR 0010](0010-mcp-side-effect-tools-shared-registry-hitl.md) §7) | Pack READMEs for external creates |
\| **Observability** | Prefer structured, safe logs/metrics; no credential or PII leakage | Existing logging patterns; extend via ticket when gaps appear |

### 7. Architecture tests, contract tests, and CI gates

Where a decision is technically enforceable, it **must** be pinned by tests
that CI already runs (`uv run pytest` in `.github/workflows/ci.yml`):
\| Kind | Role | Current anchors |
\| ---- | ---- | --------------- |
\| **Architecture tests** | Import/layout/forbidden-pattern guards | `test/architecture/*`, `test/domain/test_domain_boundaries.py` |
\| **Contract tests** | Provider-neutral offline suites per harness | `test/composition/test_design/source_contract/`, `test/composition/work_item_config_contract/` |
\| **API contract** | OpenAPI drift | `web` job `npm run api:check` |
Rules for new ADRs:
1\. Name the enforcing tests in the ADR Consequences or a Migration table.
2\. If enforcement is not yet possible, mark **Gap** and point at a follow-up
   ticket; if no ticket exists, record a proposed follow-up and obtain approval before creation (see §11).
3\. Do not weaken architecture tests to land a feature; change the ADR first
   with approval.

### 8. Compatibility, migration, deprecation, supersession

- **Backward compatibility:** Within `/api/v1`, only additive changes
  ([ARCHITECTURE.md](../../ARCHITECTURE.md)); incompatible HTTP changes need
  `/api/v2` (or an ADR that explicitly records an exception, as ADR 0005 did).
- **Migration:** Breaking persistence or identity changes ship with offline
  migrate paths and idempotent operators where ADRs already require them
  (for example ADR 0015).
- **Deprecation:** Mark retired behaviour in the owning ADR Status and keep
  docs/tests from reintroducing it (for example retired JSON catalog,
  Streamlit, scaffolding tools).
- **Supersession:** Newer ADR states which decisions it supersedes; older ADR
  Status points forward. Do not delete superseded ADRs.

### 9. Mandatory compliance checkpoints

\| Phase | Required check |
\| ----- | -------------- |
\| **Ticket planning** | List applicable ADRs; if §1 triggers, draft/update ADR before implementation approval |
\| **Implementation** | Agents and humans read listed ADRs first; refuse plans that contradict Accepted decisions |
\| **PR review** | Verify ADR citations, tests named by the ADR, no silent contract breaks |
\| **Extension development** | Follow §3–§6; add architecture/contract tests for new providers or packs |
Root [AGENTS.md](../../AGENTS.md) makes ADR discovery mandatory for AI coding
agents. All coding-agent commands and client-specific instructions that plan, implement or review work must inherit that duty.

### 10. Traceability

Every Accepted ADR that drives code must be traceable as:
```text
GitHub issue(s) ↔ ADR ↔ implementation contracts (ports/registration) ↔ automated tests
```
Minimum bar:
- ADR cites issue numbers, or explicitly records an unassigned governance decision and the pending tracking issue.
- Implementation modules or registration entrypoints are named in the ADR or
  ARCHITECTURE.md section it owns.
- Tests path(s) appear in the ADR or are added when the decision lands.
- PRs that implement the ADR reference both the issue and the ADR number.

### 11. Conflicts and gaps

**Known documentation conflict (approval required to clean up, not silently
“fixed” in feature PRs):**
- Dual `0007` filenames — historical; do not renumber without a dedicated docs
  ticket. Cite paths explicitly when linking.
**Accepted supersessions to respect (do not re-litigate in feature work):**
- [ADR 0007 retire JSON catalog](0007-retire-json-document-catalog.md)
  supersedes ADR 0001 Decision 4 for live composition.
- [ADR 0008](0008-group-modules-by-concern.md) supersedes
  [ADR 0007 pack adapters](0007-composition-pack-adapters.md) Decisions 2 and 4
  for composition layout.
- [ADR 0005](0005-consolidate-runtime-contract-on-settings.md) retires
  `/api/v1/capabilities`.
**Architecture gaps (recommend tickets; do not duplicate existing ones):**
\| Gap | Prefer existing issue if related | Suggested follow-up if still missing |
\| --- | -------------------------------- | ------------------------------------ |
\| Unique ADR numbering / index CI | — | Task: ADR index + fail on new duplicate numbers |
\| PR template ADR/compliance checklist | #104 (architecture docs epic residue) | Task: PR template section for ADR + tests |
\| Unified workflow execution architecture | #603, #605, #609 | Use those; no parallel workflow ADR without aligning |
\| PostgreSQL / shared storage strategy | #271, #282, #288 | Storage adapter ADR when selecting shared DB |
\| External MCP execution and reusable capability verification | #649 | Spike/ADR before building; implementation ownership to be established |
\| Notification channel framework | — | Only if product prioritizes; otherwise leave undeclared |
\| Broader capability-tier tests beyond AI models | #533 (done for models) | Task: extend tier language to tools/connectors where enforceable |
\| Automated ADR↔issue↔test link lint | — | Optional Task after index exists |

## Consequences

- Contributors and agents have one mandatory governance ADR to open first.
- Extension work has explicit homes and agnostic boundaries without a new
  framework.
- Capability evidence tiers become a shared vocabulary across providers and
  future extension checks.
- Enforceable decisions stay tied to pytest/CI; non-enforceable ones must carry
  an explicit gap record and tracking issue or pending follow-up rather than implied future architecture.
- Existing ADRs remain authoritative for their subjects; conflicts require
  approval and supersession, not drive-by contradiction.

## Rejected alternatives

- **Replace ARCHITECTURE.md with this ADR.** Layer tables and operational
  detail stay in ARCHITECTURE.md; this ADR governs process and extension
  standards.
- **Implement a universal extension SDK now.** Speculative; would violate the
  “no speculative abstractions” rule. Standards bind today’s seams first.
- **Renumber ADRs to fix `0007`.** High churn; deferred to an explicit docs
  task.
- **Revive `/api/v1/capabilities` for discovery.** Conflicts with ADR 0005.

## Related docs

- [ARCHITECTURE.md](../../ARCHITECTURE.md)
- [AGENTS.md](../../AGENTS.md)
- [docs/adr/README.md](README.md)
- [ADR 0001](0001-domain-agnostic-knowledge-foundation.md)
- [ADR 0005](0005-consolidate-runtime-contract-on-settings.md)
- [ADR 0006](0006-workspace-scope-identity.md)
- [ADR 0007 composition pack adapters](0007-composition-pack-adapters.md)
- [ADR 0007 retire JSON catalog](0007-retire-json-document-catalog.md)
- [ADR 0008](0008-group-modules-by-concern.md)
- [ADR 0010](0010-mcp-side-effect-tools-shared-registry-hitl.md)
- [ADR 0011](0011-project-intelligence-foundation.md)
- [ADR 0012](0012-document-identity-fingerprints-sync-state.md)
- [ADR 0014](0014-trusted-workspace-context.md)
- [ADR 0015](0015-workspace-scoped-vector-lexical.md)
- [ADR 0016](0016-permission-catalog-and-rbac.md)
- Pack example: [packs/software_delivery/README.md](../../packs/software_delivery/README.md)

