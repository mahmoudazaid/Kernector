# Architecture

Kernector is organised into layered packages so that UI frameworks cannot own
business logic and the UI stays replaceable.

**Governance:** Significant architecture, contracts, and extension patterns are
governed by [ADR 0017](docs/adr/0017-architecture-governance-and-extension-standards.md).
Decision index: [docs/adr/README.md](docs/adr/README.md). AI agents must follow
root [AGENTS.md](AGENTS.md) and discover applicable ADRs before planning,
implementing, or reviewing changes.

## Layers

| Layer | Responsibility | May import |
|---|---|---|
| `domain/` | Entities, validation, and port protocols | Standard library only |
| `application/` | Use cases and typed request/response contracts | `domain` |
| `infrastructure/` | Concrete adapters and external integrations | `domain` and approved third-party libraries |
| `packs/` | Optional executable domain packs (tools, scoring policies) | `domain` and standard library |
| `composition/` | Settings loading, factories, and dependency injection | `application`, `domain`, `infrastructure`, and enabled `packs` (lazy) |
| `presentation/` | CLI, `presentation/http/` FastAPI, and `presentation/mcp/` Streamable HTTP MCP adapter | `application`, `domain`, and `composition` |

`web/` (Next.js) is the interactive presentation client, not a Python
layer. It is outside the table above and talks to Kernector only over HTTP
(see [Next.js / HTTP presentation migration](#nextjs--http-presentation-migration)).

## Allowed dependency directions

```text
presentation ──> composition ──> application ──> domain
                      │              ▲                ▲
                      ├────────> infrastructure ──────┤
                      └────────> packs (lazy) ────────┘
```

Everything points inward toward `domain`. Nothing points outward. Shared core
layers (`application`, `domain`, `infrastructure`, `presentation`) must not
import `packs`; only composition activates an enabled pack.

## Rules

- `domain` imports nothing but the standard library. No LangChain, no
  OpenRouter, no Chroma, no UI frameworks, no `requests`, no `config`.
- `application` imports `domain` only. It never imports presentation UI
  frameworks, LangChain, or anything that performs I/O; it talks to the
  outside world through the port protocols in `domain/ports.py`.
- `infrastructure` implements those ports. It may import approved third-party
  libraries, but never `application`, `presentation`, or `composition`.
  Infrastructure does not import application because port protocols currently
  live in `domain/ports.py`. If that location changes later, the architecture
  rule must be reconsidered explicitly rather than silently weakened.
- `composition/` is the composition root. It may construct application services
  and infrastructure adapters and is the single place where those layers are
  joined. It may also load enabled executable packs lazily via an explicit
  allowlist; it must not import packs at module scope.
- `packs/` may import `domain` and the standard library only. Packs must not
  import `application`, `infrastructure`, `presentation`, or `composition`.
- `presentation` is the only Python layer allowed to import HTTP server
  frameworks (`fastapi`, `uvicorn`, `starlette`), and those belong under
  `presentation/http/**` or `presentation/mcp/**`. The `mcp` SDK belongs only
  under `presentation/mcp/**`. Presentation must call application behavior
  through `composition` and must not construct or import infrastructure
  adapters or packs directly. HTTPX is an HTTP **client** (legitimate in
  clients and tests); it is not a server-framework boundary.
- `web/` (Next.js) communicates only through HTTP to the Python API
  (versioned product endpoints under `/api/v1/…` and unversioned
  `GET /health`). It must never **directly import, call, configure, or
  expose** infrastructure adapters, and must never import Python packages,
  connect to Chroma, call embedding or LLM providers, use document
  extractors, import packs, reach into composition, or otherwise access
  Python internals. Infrastructure may still run **indirectly** via
  `web/ → HTTP → presentation/http/ → composition → application ports →
  injected infrastructure adapters`.

## Composition root

`composition/container.py` wires concrete infrastructure implementations into
application services. Presentation is not the composition root.

Connector and upload flows live beside it, one package per concern:
`composition/github/`, `composition/google_drive/`, `composition/jira/`, and
`composition/documents.py`. They reach shared factories (catalog, vector store,
ingest) through `container` at call time, and `container` imports them only
lazily, so the dependency points one way. `container` decides *whether* to
wire a concern; the concern's package decides *how* (default stores, clients,
adapters). New modules go into a concern package in every layer, not at the
layer root ([ADR 0008](docs/adr/0008-group-modules-by-concern.md)).

### Shared operation progress

[ADR 0019](docs/adr/0019-shared-operation-progress.md) defines one
process-local progress ledger for connector sync, document ingest (including
nested embedding), and chat ask/approval. Packages:

| Layer | Package |
| --- | --- |
| Domain | `domain/progress/` — snapshot, ports, vocabulary pattern |
| Application | `application/progress/` — lifecycle, `report_stage`, GET use case |
| Infrastructure | `infrastructure/progress/` — in-memory store (sole production adapter for #322) |
| Composition | `composition/progress/` — one wired store, vocabulary, read policy |
| Presentation | `presentation/http/operation_tracking.py`, `routes/operations.py` |

Clients send `X-Kernector-Operation-Id` (UUIDv4) on mutating POSTs and poll
`GET /api/v1/operations/{id}` (1A). Progress failures never change business
results; invalid `OPERATION_PROGRESS_*` settings fail startup. Live progress
requires a **single API process** until a shared-storage Story (blocked by
#322 and #271).

## Next.js / HTTP presentation migration

See [ADR 0002](docs/adr/0002-nextjs-presentation-migration.md) for the full
decision record. Streamlit retirement is recorded in
[ADR 0004](docs/adr/0004-retire-streamlit-presentation.md). Next.js UI chrome
follows the Instrument panel identity in
[ADR 0003](docs/adr/0003-nextjs-instrument-panel-visual-identity.md). The
client-facing runtime contract (`GET /api/v1/settings`) is recorded in
[ADR 0005](docs/adr/0005-consolidate-runtime-contract-on-settings.md). Target flow:

```text
web/ (Next.js) ──HTTP──> presentation/http/ (FastAPI)
                              │
                              ▼
                         composition → application → domain
                                         ▲
                                   infrastructure
```

Next.js is the sole interactive UI; it reaches composition only through the
FastAPI HTTP adapter. FastAPI-published OpenAPI is the TypeScript contract
source of truth. Within `/api/v1`, only backward-compatible additive changes are
allowed; removals, renames, required-field additions, type or semantic
changes, and incompatible Problem Details changes require `/api/v2`
(deprecated operations stay marked in OpenAPI until a future major version).
[ADR 0005](docs/adr/0005-consolidate-runtime-contract-on-settings.md) records
an intentional exception that consolidates runtime bootstrap onto
`/api/v1/settings` and retires `/api/v1/capabilities`.
`web/` uses **`npm`** (`package-lock.json`, `npm ci`, and Node-version pinning
land in [#126](https://github.com/mahmoudazaid/Kernector/issues/126)). HTTP
failures use [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html) Problem
Details (`application/problem+json`). After `#125`,
[#126](https://github.com/mahmoudazaid/Kernector/issues/126) (shell) and
[#81](https://github.com/mahmoudazaid/Kernector/issues/81) (HTTP adapter +
layer-boundary / error tests) may proceed in parallel;
[#127](https://github.com/mahmoudazaid/Kernector/issues/127) owns the typed
client and local contract-drift check (needs both `#126` and `#81`); run
`npm run api:check` from `web/` (requires `uv`).
Dual-stack PR CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml),
[#128](https://github.com/mahmoudazaid/Kernector/issues/128)) runs that drift
check alongside Python and Next foundation jobs.

### Client session state (`web/`)

The active chat turn lives in browser storage under
`kernector:active-session:v1` (`web/lib/session/active-session.ts`, owned by
[#14](https://github.com/mahmoudazaid/Kernector/issues/14)): composer **draft**
plus **messages** (citations / tool outcomes carried opaquely). The store is
**domain-neutral** — shared presentation never interprets pack payloads, the
same rule as `AskResponse.tool_outputs`. Compare / Story (or any pack) session
state is **pack-presentation-owned** and must use a separate key prefix
(`kernector:pack:…`), never a field on the shared session. Legacy
`kernector:chat-messages:v1` (#235) is a write-through mirror and a read
fallback when the session key is absent or unusable. Runtime settings stay on
`kernector:runtime-settings:v1` and must not clear session keys.

Local end-user auth (#182 / [ADR 0013](docs/adr/0013-local-user-auth-and-preferences.md))
uses an HttpOnly `kernector_session` cookie via the same-origin Next BFF
(`/api/v1/auth/*`, `/api/v1/me/preferences`). CSRF is re-derived from the
session id and a server-only key. Preferred provider/model for signed-in users
live in SQLite preferences; generation knobs use a per-user client key.
The Next.js Hub gates every product route on a signed-in session (middleware
cookie check plus client `AuthGate` after `GET /me`). That gate is
browser-side only for Hub chrome; FastAPI product routes require a trusted
caller (#447 / ADR 0014): session → membership-backed workspace selection →
`ProjectAccessCaller` → `ProjectAccessPolicy` before catalog/retrieval/provider
work. Workspace membership and explicit project grants live in `auth.sqlite`
(#446): `MembershipStore` + `ProjectGrantStore`, default-deny
`ProjectAccessPolicy` via `build_project_access_policy`, and operator bootstrap
through `presentation.cli.grant_workspace_access`. #447 unblocks #269 and #449
(trusted workspace binding input). Action RBAC is ADR 0016 / #456
(`AuthorizationPolicy`, `auth_system_roles`, dual-check with
`ProjectAccessPolicy`). This is single-host SQLite only (#271 / #270 for
multi-instance).

## Knowledge foundation

Kernector’s reusable core is **domain-agnostic**. Business vocabulary lives in
optional packs; provider-specific ingestion lives in replaceable connectors.
See [ADR 0001](docs/adr/0001-domain-agnostic-knowledge-foundation.md).

### Generic core pipeline

Normalized knowledge enters as `SourceDocument`, then follows a shared path:
chunk → embed → vector store → retrieve (with provenance). Domain and
application layers stay origin-agnostic; they do not model tickets, Jira, or
other provider types as permanent core entities.

### Citation standards (ADR 0020 / #334)

Answer provenance uses application `Citation` (`application/contracts.py`) and
the `application/citations/` concern package (`build_citations`,
`CitationNavigation`, `ParentSourceReference`, `CitationResolver` port,
`CitationUrlPolicy` / `CitationDisclosure` ports).
Closed `EvidenceLocation` types and the `LocationProvenance` port live in
`domain/citations/` so infrastructure parsers/adapters can attach locations
without importing `application`; `application/citations/location.py`
re-exports those types for Citation / contracts. HTTP / MCP wire projections
are unchanged here (#703/#704).

- **Trusted provenance only:** `title`, `canonical_uri`, `location`,
  `source_revision`, `parent_source`, and navigation facts come from parser /
  connector / catalog / trusted pipeline — never LLM-inferred.
- **Closed location model:** at most one display `EvidenceLocation`
  (`page`, `paragraph`, `cell_range`, `slide`, `line_range`, `section`,
  `anchor`) from `domain.citations.location`. Unknown types and invalid
  bounds are rejected (`DomainValidationError` at the domain boundary).
- **Location provenance producer boundary (#698 / ADR 0020 D3):** optional
  raw `location_provenance` may attach on `SourceDocument` at create time
  **without** Protocol/`accept` checks. The sole soft-reject boundary is
  ingest → `accept_location_provenance` (`domain/citations/provenance.py`):
  invalid → strip to absent + closed reason log; empty → absent; valid →
  rebuild with immutable `AcceptedLocationProvenance` (no live producer).
  Segment rule is non-decreasing `start` only (overlaps / same-start
  allowed). Modes are exclusive: non-empty segments **xor**
  line-addressable. Content/metadata/processing fingerprints ignore
  provenance. Chunk location derivation / persistence is `#700`. Real
  format/connector producers plug in via a producer-independent fixture
  Protocol (`test/domain/citations/location_provenance_conformance.py`)
  for `#699` — each fixture declares a single mode (`segments` or
  `line_addressable`); shared suite code is not edited per producer.
- **Multi-location degradation:** set `location` only when a single location
  fully covers the cited content; otherwise `location=None` (prefer
  `source_only` + `not_resolvable` / `legacy_ingest` when navigation is
  supplied). Contiguous merges are owned by later extraction Stories.
- **Navigation ≠ authorization:** structural `available` requires a non-blank
  `canonical_uri` but does not imply the caller may open it. Runtime URL
  trust and dual-gate RBAC live in `#697`: application
  `CitationDisclosure` + `CitationUrlPolicy` (ports only; no
  `composition` import), with the sole URL-policy / per-workspace trusted
  origins builder under `composition/citations/`. Unauthorized evidence is
  omitted; URI-policy failure clears URI fields and sets
  `navigation=unavailable`. Callers (#696) must pass
  `TrustedCitationScope` from trusted provenance — no caller-workspace
  fallback.
- **Boundary with #273:** citations are answer provenance;
  `AskRequest.grounding*` is request input — do not share or redefine those
  types as citation types.

### Knowledge connectors

`KnowledgeConnector` (`domain/ports.py`) is the replaceable adapter port:
`list_documents()` returns provider-neutral `ConnectorDocument` values, and
`fetch_document()` returns a `SourceDocument`. Implemented connectors:

- Google Drive (`infrastructure/connectors/google_drive/`) — Hub user OAuth
  plus CLI service-account sync.
- GitHub (`infrastructure/connectors/github/`) — Hub user OAuth plus CLI PAT
  sync for allowlisted repo files and optional ProjectV2 Issues.
- Jira Cloud (`infrastructure/connectors/jira/`) — Hub Atlassian OAuth 2.0
  (3LO) only. The grant stores one selected site (`cloud_id`, `site_url`) and
  project keys; issues map to Markdown `SourceDocument`s with source id
  `{cloudId}/{PROJECT}:{KEY}` and the issue `updated` timestamp as revision.
- Jira Data Center / Server (`infrastructure/connectors/jira/data_center.py`)
  — Personal Access Token from `JIRA_DC_TOKEN` (settings only, never
  persisted) against `/rest/api/2`. It shares the provider-neutral
  `JiraClient` protocol, `JiraIssueDocuments` mapping (with
  `render_text=wiki_to_markdown`), selection, purge, and sync with Cloud.
  Source ids use the neutral instance id (`serverId`, or a base-URL hash):
  `{instanceId}/{PROJECT}:{KEY}`; documents carry `jira_instance_id` and no
  `cloud_id`. Cloud and Data Center are mutually exclusive at settings load.

Xray test creation (#199) is a write adapter, not a knowledge connector:
`XrayTestImporter` (`domain/ports.py`) over neutral models in
`domain/test_management/xray.py`. `infrastructure/connectors/xray/` has
separate Cloud (`cloud.py`, GraphQL) and Server/DC (`server.py`, Jira REST
with discovered custom fields) importers sharing a process-wide schema cache
(`schema.py`), safe error mapping (`errors.py`), and sequential per-test batch
semantics (`batch.py`). Neither the pack nor the domain sees `customfield_*`
ids. Process `XRAY_DEPLOYMENT` enables Xray; the workspace Hub Jira edition
selects the Cloud vs Server/DC importer (#569). Server/DC uses the Hub
workspace base URL and vault bearer. Cloud requires `XRAY_CLIENT_*` plus
`XRAY_JIRA_CLOUD_ID` matching the workspace site.

Test file scenario preview (#396) is the read side of that flow: a pure
parser in `packs/software_delivery/test_files/` turns caller-supplied `.robot`
and `.feature` text into typed scenario specs (steps, tables, doc strings,
Examples, tag roles). It reads no files and takes no Jira/Xray client. Tag
names come from `XRAY_TEST_TAG`, `XRAY_STORY_TAG` and `XRAY_MANUAL_TAGS`,
loaded even when `XRAY_DEPLOYMENT` is unset.

Creating tests from those files (#397) adds `XrayIssueLookup`
(`find_issues`, `linked_tests`) beside `XrayTestImporter`; both deployment
adapters implement both. Lookups fail closed: only Server/DC 404 reports a key
missing, and Cloud's bounded, batched `getTests` / `getCoverableIssues`
searches leave unreturned keys unresolved. The tool plans first (all reads,
matching in `test_files/matching.py`, shared with #398, and spec building)
and then writes one spec per `import_tests` call, stopping on any outcome that
may have written a test. Story issue types (`XRAY_STORY_ISSUE_TYPES`) and the
optional component (`XRAY_DEFAULT_COMPONENT`) come from settings.

Updating tests from those files (#398) adds `XrayTestUpdater`
(`capabilities`, `test_details`, `update_test`), also implemented by both
adapters. The pack diffs each matched test into an `XrayTestPatch`, a sparse
patch whose invariants are enforced in the domain, and adapters serialize only
its members. Server/DC checks each change against the test's editmeta; Xray
Cloud reports `jira_fields=False` because its GraphQL API cannot change Jira
fields with Xray-only credentials. A write that may have happened raises
`XrayUpdateUncertainError` (`partial` once part of a sequence succeeded); a
type switch that does not read back raises `XrayUpdateNotConfirmedError`.

Writing keys back into those files (#399) closes the loop without a port:
`test_files/writeback.py` rewrites the caller's text from the parser's layout
(`parse_test_file_layout`: tag rows, header and body boundaries, comments) and
the shared tag classifier, and `test_files/key_ownership.py` checks the final
mapping across all files. The tool returns full text plus a unified diff; the
client applies it, so Kernector never writes files or repositories and makes
no Jira/Xray calls. Results over `MAX_XRAY_KEY_WRITEBACK_RESULT_BYTES` are
rejected, never truncated. Recorded, not changed: the #397 `created` map omits
`EXISTS_UNTAGGED` keys (callers build them from `results`), the Robot parser
ignores inline header cells and comment-only rows, file-scope Xray markers are
rejected, and chat over HTTP exposes only `result_chars`, so applying the
rewrite needs an MCP client.

Pulling Xray tests into files (#400) is the reverse direction: `XrayIssueLookup`
gains `list_tests` (project-wide, optional component) and
`story_naming_context` (epic absent / present / failed for new-file naming);
both Cloud and Server adapters page with key deduplication and fail closed on
non-advancing pages. The pack converts `XrayTestDetails` to Robot / Gherkin
scenario text (`test_files/from_xray.py`), proposes a target suite/feature
(`pull_target.py`), and returns content plus unified diffs (`pull_apply.py`)
without writing Jira or disk. Known local XRay keys are skipped globally before
detail reads. Every call needs human approval; `dry_run` runs the same resolution
and only omits file content/diffs.

Drive/GitHub/Jira failures map to a small domain taxonomy: `ConnectorAuthError` for
rejected credentials or permissions, `ConnectorUnavailableError` for throttling
and transport outages, and `ConnectorError` for other adapter failures.
Exception messages are fixed; raw provider bodies stay on `__cause__` only.

Presentation exposes HTTP status, user OAuth, and sync for Drive, GitHub, and
Jira under `/api/v1/connectors/{google-drive|github|jira}/…`. Knowledge Hub panels start
OAuth via the backend start URL and never store tokens. Grant JSON lives under
`data/*-oauth-*.json` (gitignored). The Drive CLI remains on the service-account
path; the GitHub CLI uses `GITHUB_TOKEN` from the environment only.

Drive synchronization compares Drive `version` to `CatalogDocument.revision`
and skips unchanged `READY` rows. Drive sync is **add/update-only** (no remote
deletion reconciliation). GitHub sync opts into hard-delete reconciliation for
`source_type=github` when the listing completes with zero `FAILED` outcomes;
incomplete listings must raise rather than return a short list. Jira sync
reconciles `source_type=jira` rows under the selected `{cloudId}/` prefix and
connector id the same way; a repeated `nextPageToken` or more than
`JIRA_MAX_ISSUES` issues raises before any catalog write. Composition
(`composition/jira/cloud.py`) owns Atlassian refresh-token rotation: it persists the
rotated access and refresh tokens together under the grant lock before
retrying, and an `invalid_grant` refresh clears tokens and moves the
connection to `reauthorization_required`. Deselecting a project, switching
sites, and disconnecting purge the matching Jira rows. Atlassian has no public
revoke endpoint, so disconnect is local only. In Data Center mode,
`composition/jira/cloud.py` dispatches to `composition/jira/data_center.py`, which
keeps a token-free state file (`data/jira-dc-*.json`: instance identity,
projects, connector id, last sync, `credentials_rejected`). A rejected token
sets `credentials_rejected`; the next authenticated success clears it. The
client validates each search response (`startAt` echo, `total`), while
`JiraIssueDocuments` owns the cross-page `total` invariant. OAuth and site
operations raise `JiraDataCenterModeError` (HTTP 409). Concurrent HTTP
syncs are unguarded server-side: the client `busy` flag covers one tab, but two
tabs or a direct `curl` can run at once. Multi-instance claim is deferred (#270).
Scheduled sync and webhooks are out of scope.

### Optional domain packs

Kernector distinguishes **source kinds** from **domain packs**:

- **Source kind** answers “where did this evidence come from?” — Story, test,
  Confluence, SRS, OpenAPI, code, upload, or another connector. Provenance stays
  on generic `SourceReference.source_type` (opaque string) in the shared domain.
- **Domain pack** answers “what business interpretation should be applied?” —
  for example Software Delivery test design.

**Content packs** supply example knowledge (`data/knowledge/packs/…`).
**Story Intelligence** remains the first content example. Optional task prompts
load from `prompts/packs/<name>/` when listed in `PROMPT_PACKS`; none ship by
default. Pack metadata fields (for example SDLC-shaped
`doc_type` or `severity`) are example metadata, not platform requirements.
Task-prompt packs are optional: the app starts and General mode works with zero
enabled prompt packs.

**Executable packs** under `packs/` contribute domain tools and pack-local
workflows. The first is `packs/software_delivery/`. Its scaffolding
risk/generate/Markdown-export tools were retired (#285), and the deterministic
orchestration chain behind them was removed (#365). Google Drive export (#309) and
**Test Design** (#293 / #300) are recognized via composition ``WorkflowSignal`` probes
injected into the pack-neutral ``TurnRouter`` (#312). Incomplete intents
clarify instead of falling through to grounded RAG (#304, #310). Shared
`application/markdown.py` (#305) is a reusable deterministic CommonMark
renderer for typed documents — not an agent-callable Tool, not Drive- or
pack-specific; later export flows (for example #197) map content into its
neutral contracts. The **Test Design**
workflow (#293 / #300) is pack-local (not an agent `Tool`): after a ready
``tool_workflow`` decision, composition builds a fixed server answer and
`Start Test Design` action with a canonical `source_locator`; create then
fetches that Issue live via `LiveSourceReader`
(OAuth preflight first; no catalog/vector/RAG). Coverage planning under
`packs/software_delivery/test_design/` (`SuggestTestCandidates`) persists
candidates via a namespaced versioned workspace store through confirm
(`ready`). Detailed manual/Cucumber generation (`GenerateTestCases`, #300)
runs after confirm into `case_editing`, with per-candidate type, automation
fit, evidence fingerprint matching, and explicit regenerate/overwrite rules.
Manual cases store Kernector-owned Preconditions, Steps, and Expected Result
lists; Cucumber shares one Feature/Background. Destination sync (Xray,
AssertThat, etc.) is an outbound adapter concern, not part of the draft schema.
Always-mounted `/api/v1/test-design/*` routes (including `/generate`) return
`test_design_unavailable` when the pack is off. Enable via
`DOMAIN_TOOL_PACKS=software-delivery`
(CSV; default empty). Composition loads packs through an explicit allowlist
manifest and `importlib` only for configured IDs — a disabled pack is neither
imported nor registered.
``SOFTWARE_DELIVERY_AGENT_LOOP`` (default ``false``) selects the LangGraph
agent on the Drive-export ``tool_workflow`` path when the flag is on. When the
flag is off, recognized Drive-export intent clarifies as ``tool_unavailable``
(never RAG for clear/partial export commands; docs/prose mentions of export
still reach grounded RAG). No deterministic chain is wired: with the flag off,
or the pack disabled, the chat tool runner reports domain tools as unavailable.

**Decision (#365):** the dormant deterministic chain (risk score, test-case
generation, Markdown export, evidence bundle, and their run-view, HTTP, and web
projections) was removed entirely rather than kept for provenance. The
agent-loop Drive export path is the only pack tool run. An architecture test
(`test/architecture/test_no_retired_risk_tool.py`) keeps the retired risk tool
out of tracked files, except historical sprint docs.

#### Multi-source tool flow

```text
connector/upload → SourceDocument → chunks/index
       → authorized cross-source retrieval → evidence bundle
       → optional domain tool (when registered under tools/)
       → cited / structured result
```

Chat-time routing shares one chat surface across grounded RAG, labelled
non-RAG general answers, clarification, and pack workflows (#312).
``TurnRouter`` (``application/turn_routing.py``) is the single pre-retrieval
decision boundary. Domain/application code stays pack- and LangGraph-neutral;
composition injects ``WorkflowSignal`` probes and builds handoffs/tool runs
**after** the decision.

The Next.js **Software Delivery tool-run panel** (#161) renders the typed
composition view's tool calls and summary; the Drive receipt and missing
destination flags travel on the same view. Live chat turns feed it through the
#178 projection adapter (``project_software_delivery_run_view``), not by parsing
opaque ``AskResponse.tool_outputs``. The adapter recognises only the Drive
export receipt and the missing-destination outcome; anything else fails as an
unrecognised result. The panel is absent when no typed view was projected
(RAG / non-pack turns). There is no standalone tool-run form: the only path
that retrieves and orchestrates is the chat-time one described below.

``AskResponse.tool_outputs`` remains ``Sequence[InvokeToolResponse]`` — opaque
tool name plus opaque result string. Generic ``InvokeTool``, ``AskResponse``,
and shared presentation code never interpret pack payloads. Presentation views
(``SoftwareDeliveryRunView``, ``ToolCallView``, etc.) are **not** stored on
``AskResponse``.

The generic ``ToolCallView`` envelope carries tool name, success/failure
status, and an explicitly authored summary (≤120 characters) built from typed
metadata such as the Drive receipt — never from
``InvokeToolResponse.result`` or truncated opaque payloads. Raw tool payloads
are never stored, exposed, or rendered. Shared presentation code stays
pack-agnostic; Software Delivery renderers live in `ToolRunBlock`
(`web/components/chat/ChatPanel.tsx`), which consumes only the typed projection
and never imports pack-named modules.
``AskResponse.tool_outputs`` is never populated by ``AskKnowledge`` itself: the
application layer may not import ``packs``, so the vocabulary that recognises a
tool request cannot live there.

#### Conversational intent router (#312)

``TurnRouter`` / ``classify_turn`` (``application/turn_routing.py``) is the
**single** pre-retrieval routing boundary. It emits a ``RoutingDecision`` with
``kind`` ∈ ``tool_workflow`` | ``clarification`` | ``grounded_answer`` |
``general_answer``. ``RunMeta.intent`` is that kind; ``routing_confidence`` is a
**fixed heuristic score** (not calibrated probability); ``ambiguous`` marks
conflicts/mixed cues; reasons are allowlisted codes only.

**Pre-routing rule:** non-empty ``AskRequest.prompt_key`` skips the router and
delegates to ``AskKnowledge`` with ``path=task_prompt``.

**Aggregation (deterministic):**

1. Conflicting workflow signals → ``clarification``
2. Any incomplete signal (recognized intent, not ready) → ``clarification``
   (never RAG; never unauthorized tools)
3. Exactly one ready signal → ``tool_workflow``
4. No signals → cue heuristics: mixed general+project → clarify; clear general →
   ``AskGeneral``; project/default → grounded RAG
5. Disabled/unavailable tools for a recognized workflow → incomplete
   (``tool_unavailable``), never RAG

**Intent vs readiness:** signals separate “user asked for this workflow” from
“required inputs exist”. Test Design is ready only with exactly one Issue
locator; Drive export is ready only with a clear export-to-Drive phrase **and**
a draft with selected titles (and agent loop enabled). Partial phrases and
missing payloads clarify (#304, #310).

**Follow-ups:** bare “yes”/short affirmatives from raw history never promote to
``tool_workflow``. Structured clarification context is stored per
``conversation_id`` (process-scoped
``InMemoryClarificationContextStore``) when a turn clarifies. The next turn
loads that context into WorkflowSignals: a Test Design follow-up that supplies
a valid Issue locator (URL, ``owner/repo#N``, or ``owner/repo/N``) becomes
``tool_workflow`` without restating the command phrase; bare numbers or “yes”
for Test Design stay on clarification (never RAG). A Drive partial-export
clarify followed by “yes”/“ok” confirms ``export_confirmation`` and becomes
``tool_workflow`` when a draft with selected titles is ready (otherwise
``missing_fields``); raw history alone still does not promote. Context is
cleared on tool_workflow, grounded, or general paths.

**AskGeneral** (``application/ask_general.py``): ``ChatModel``/``AskService``
only — no retrieve, no citations. System policy forbids project/repository
source facts; the router must not choose ``general_answer`` when project cues
are present.

Composition injects ``WorkflowSignal`` probes
(``composition/chat/workflow_signals.py``) and builds Test Design handoff actions
**after** a ready decision. HITL / tool authorization remain separate from
intent routing. Domain/application never import LangGraph.

#### Chat-time tool execution (#170 / #309)

``ToolAugmentedAsk`` (``composition/chat/tool_augmented_ask.py``) applies the
task-prompt pre-rule, runs ``TurnRouter``, then dispatches. Drive
``tool_workflow`` runs through ``PackSoftwareDeliveryChat`` when the agent loop
is on.

A matched Drive turn runs through ``PackSoftwareDeliveryChat``
(``composition/software_delivery/chat.py``): filter-less cross-source retrieval
with the relevance threshold applied in composition → ``require_evidence`` →
agent orchestrate via the opaque tool boundary,
wrapped in a ``ToolCallRecorder`` that keeps one ``InvokeToolResponse`` per
successful call. The reply is composed deterministically from the tools' typed
results — the Drive export receipt or the missing-destination prompt — never
from a second model call. The same typed outcomes are
projected into ``SoftwareDeliveryRunView`` on ``ToolRunOutcome.run_view``
(#178); that view is **not** placed on ``AskResponse``.

**Agent loop (#43), opt-in:** ``SOFTWARE_DELIVERY_AGENT_LOOP`` (default
**false**) wires the pack ``orchestrate`` callable to a LangGraph-backed
``ToolCallingAgent`` adapter (``infrastructure/agents/langgraph_tool_agent.py``)
wired through ``composition/software_delivery/agent.py``. Intent selection,
retrieve → recorder → ordered ``tool_outputs``, stop handling, and sanitized
``ToolRunFailedError`` stay on the #170 path. Domain and application must not
import LangGraph; ``langgraph`` is an infrastructure I/O package. It is the
only pack tool-run path; the deterministic chain was removed (#365).

**Short-term thread memory (#213):** when the agent loop is on, composition owns
a process-scoped ``InMemorySaver`` (``composition/chat/short_term_memory.py``) keyed
as ``{workspace_id}:{conversation_id}`` where ``workspace_id`` comes only from
trusted server config (``DOCUMENT_CATALOG_WORKSPACE_ID``) and ``conversation_id``
is the client thread id from #246. Checkpoints are **process-local** and are
**lost on process restart**. Deleting a conversation *best-effort* clears only
that thread's checkpoint (idempotent; missing checkpoint is success); a failed
clear leaves the checkpoint until process restart. There is no workspace-wide
or global clear and no normal-UI "reset memory" control. Long-term memory is
deferred to #299. Absent ``conversation_id``, the agent stays stateless.

**HITL tool approval (#214):** allowlisted tools (Drive export, Xray test
creation, #199 and #397, Xray test updates, #398, and pull into files, #400)
pause via LangGraph ``interrupt()`` immediately before ``Tool.run``. Pending Tool
arguments stay in process-local checkpoint/ledger state; the browser sends only
``approve`` / ``reject``. The same ``InMemorySaver`` process-local limits apply:
a restart drops pending approvals and decision ledgers. Resume uses
``Command(resume=...)`` on the same ``{workspace_id}:{conversation_id}`` thread.
LangGraph stays in infrastructure; packs/domain/application stay free of it.

Two properties are worth naming because they are easy to lose:

- **Input safety still applies.** A tool turn skips ``AskKnowledge``, but it
  retrieves through ``RewriteAndRetrieveKnowledge``, which applies
  ``reject_unsafe_query`` and the length cap before returning hits — and hits
  are required before any tool is invoked.
- **Citations come from the raw hits**, not from the evidence bundle, which
  merges chunks by ``(source_type, source_id)`` and loses ``chunk_index``.
  Row-level provenance survives only outside that merge.

Next.js chat surfaces a tool turn in this order: reply → citations → opaque
**Tools used** → #161 projected panels (when a view is present) → **Run
details**. ``ToolAugmentedAsk.consume_tool_run_view`` (forwarded by
``CorrelatedAsk``) hands the typed view beside — not inside — ``AskResponse``
to the HTTP chat mapping; the Next.js chat UI renders projected results without
importing pack-named modules or ``packs``.

#### Tool invocation boundary (#92 vs #95 vs #161 vs #170 vs #178 vs #43)

- **#92** — pack-local contracts and scoring; generic ``ToolRegistry`` + single-tool
  ``InvokeTool`` that treats arguments and results as opaque strings.
- **#95** — orchestration over a retrieved evidence bundle (delivered; removed
  in #365).
- **#161** — presentation-only renderers and the generic ``ToolCallView`` envelope;
  testable with fixtures.
- **#170** — chat intent → retrieve/orchestrate → populate
  ``AskResponse.tool_outputs`` with opaque ``InvokeToolResponse`` entries
  (delivered; deterministic orchestrate removed in #365).
- **#178** — composition projects typed pack outcomes into
  ``SoftwareDeliveryRunView`` on ``ToolRunOutcome.run_view``; Next.js chat
  renders #161 panels from the projected view without putting views on
  ``AskResponse`` (delivered).
- **#43** — optional LangGraph agent orchestrate behind
  ``SOFTWARE_DELIVERY_AGENT_LOOP`` (default off); same runner ledger and error
  taxonomy. The only pack tool-run path, used by Drive export (#365).

### Grounded ask: system policy vs optional task prompts

Chat over ingested documents is orchestrated by `AskKnowledge`. The Next.js
chat UI is **intent-first**: there is no Mode selector and no preselected
workflow form. Ordinary chat turns use General grounded chat
(`AskRequest.prompt_key` unset); composition routes explicit Software Delivery
intents (Test Design, Drive export) when the pack is enabled. `PromptRepository`
and `AskRequest.prompt_key` remain so saved commands / role instructions (#149)
can supply optional task text later without restoring a pre-chat Mode control.

The inputs that reach the model sit in **different privilege tiers**. The tier
is decided by placement, not by wording — a rule stated in prose can be argued
with by text the model reads later, but text that never reaches the system role
cannot impersonate the policy that constrains it.

| Tier | Input | Placement |
|---|---|---|
| Platform policy | `GROUNDED_RAG_SYSTEM` (`application/grounded_rag_policy.py`) | the `system` argument, **alone** |
| Untrusted evidence | retrieved chunks with provenance | a `Message` between `BEGIN/END_RETRIEVED_CONTEXT` markers |
| Optional task instruction | `PromptVariant.system` when `AskRequest.prompt_key` is set (API / future saved commands) | a `Message` after the context |
| User input | `AskRequest.query` | the final user `Message` |

These layers stay separate end to end:

- **System policy** — grounding, provenance, trust boundaries, authorization,
  safety, citations, and uncertainty; never replaced by user text.
- **Role / saved instructions** (#149) — optional chat-invoked context; cannot
  override platform policy.
- **User intent** — free-text chat; pack intent policy may select zero or one
  allowlisted capability.
- **Retrieval context** — untrusted evidence with provenance markers.
- **Tool schemas / typed outputs** — pack-owned contracts projected at the
  composition edge; shared presentation stays pack-agnostic.

Retrieved document text is attacker-influenceable: anyone who can get a document
ingested chooses its words. A pack prompt is author-supplied but still
lower-trust than platform policy. Neither is concatenated into the system
string, which is what makes "composed with, never substituted for" a structural
property rather than a matter of string ordering.

**Defense in depth, not complete protection.** Structural placement is the
primary bound. `AskKnowledge` and `RewriteAndRetrieveKnowledge` also reject a
small set of deterministic injection patterns on user/query (and history)
inputs before retrieval or generation — see `application/input_safety.py`.
That matcher is incomplete by design: novel phrasing can slip through, and a
pass must not be treated as proof the input is safe. Packs may add stricter
literal patterns via `extra_reject_patterns` frontmatter. Retrieved chunk text
is never pattern-rejected (documents stay untrusted-by-design); instead,
`_context_message` defangs literal `BEGIN/END_RETRIEVED_CONTEXT` markers inside
attacker-authored fields so a stored document cannot close the untrusted block
early.

The policy is a module constant, so `PROMPT_PACKS` can neither hide it nor offer
it as a selectable Mode. Where each kind of prompt is stored is recorded in
[ADR 0009](docs/adr/0009-prompt-storage-by-role.md). `AskRequest.prompt_key=None` means General chat (no
task template). Next.js chat always submits General turns; optional `prompt_key`
use stays on the application contract for #149.

Generation runs through `AskService`, so the domain settings allowlist
(`domain/model_settings.py`) is applied in exactly one place.

**Insufficient evidence means no *relevant* evidence, not an empty result set.**
Retrieval is top-k by cosine similarity, so a non-empty store returns `k` chunks
for any query however unrelated. `RELEVANCE_THRESHOLD` is the floor a chunk must
clear to count as evidence; when nothing clears it, `AskKnowledge` returns a
fixed insufficient-knowledge answer with no citations and never calls the model.
The agentic grounded path (`AskKnowledgeWithAgent` / `RetrieveKnowledgeTool`)
applies the same floor before recording citations, as does the pack retrieve
binder. The shipped default of `0.0` discards only actively dissimilar chunks —
it is a floor, not a tuned value, and the right number depends on the embedding
model and corpus.

### Replaceable connectors

Connectors normalize external payloads into `SourceDocument` before the shared
pipeline. Names only (no implementation commitment in this document):

- File upload (TXT, Markdown, PDF)
- Seed JSON corpus adapter
- Future: Confluence
- Implemented: Google Drive, GitHub, Jira Cloud, Jira Data Center / Server

### Catalog adapter

Uploaded-document lifecycle metadata uses the `DocumentCatalog` port.
Composition wires only `SqlDocumentCatalog`, bound to one `workspace_id` per
adapter instance. Uniqueness is `(workspace_id, source_type, source_id)` per
[ADR 0006](docs/adr/0006-workspace-scope-identity.md). The port stays
unscoped. Application and presentation do not branch on adapter type.

- **SQLite path** — `DOCUMENT_CATALOG_SQL_PATH` (default
  `data/catalog/catalog.sqlite`). Blank values are stored as absent and fail at
  catalog build, not process bootstrap.
- **Workspace** — `DOCUMENT_CATALOG_WORKSPACE_ID`. There is no reserved
  `"default"` workspace. `load_settings()` stores the stripped value when
  present (blank is absent) and does not validate charset or length.
  Composition requires a valid workspace when building `SqlDocumentCatalog`
  and maps absence/malformation to `ConfigurationError`.
- **Retired keys** — Non-blank `DOCUMENT_CATALOG_BACKEND` or
  `DOCUMENT_CATALOG_PATH` fail at catalog build with `ConfigurationError`
  (not at process bootstrap). Remove them after migrating from JSON.

**Upgrading from JSON.** Before upgrading past the release that removed the
JSON adapter ([#261](https://github.com/mahmoudazaid/Kernector/issues/261)),
operators with rows in `data/catalog/uploads.json` must run the migrator on
that prior release, then remove `DOCUMENT_CATALOG_BACKEND` and
`DOCUMENT_CATALOG_PATH` before starting the upgraded build. See
[README.md](README.md) and
[ADR 0007](docs/adr/0007-retire-json-document-catalog.md).

**Journal mode.** Official SQLite WAL-reset fixes are 3.51.3+, 3.50.7+ within
3.50, and 3.44.6+ within 3.44. Verified fixed builds use `PRAGMA journal_mode=WAL`.
Affected or unverified builds use rollback-journal (`DELETE`) with
`BEGIN IMMEDIATE`. WAL still requires a local filesystem and same-host
processes — not NFS, network volumes, or distributed writers across hosts.
SQL catalog startup does not refuse a journal mode.

**Upload blob store.** Original upload bytes live under
`DOCUMENT_UPLOAD_BLOB_PATH` (default `data/uploads`) as flat files keyed by
`source_id` only — not by workspace. Preview and download
(`GET /api/v1/documents/{source_id}/content` and `/download`) resolve the
catalog row first, then read the blob. The store is last-write-wins with no
point-in-time recovery: restoring a catalog backup does not restore blobs.
Same-host concurrent writers are safe via `os.replace` plus a per-path lock.

**Rollback.** Stop catalog writers, then restore from a SQLite-produced backup
(`Connection.backup` or `VACUUM INTO`). Do not assemble a live `.sqlite` file
together with WAL/SHM files by hand.

### Project Intelligence

[ADR 0011](docs/adr/0011-project-intelligence-foundation.md) decides project
identity (`workspace_id + project_id`), explicit source-to-project
associations, artifacts, evidence-backed relationships, project contexts,
components, and relational storage in the existing SQLite database. The child
tickets of [EPIC #369](https://github.com/mahmoudazaid/Kernector/issues/369)
build it.

#### Project identity and associations (#372)

- **Identity.** A project is `workspace_id + project_id` (`prj_<hex>`, opaque)
  with a unique per-workspace `slug`. There is no default project.
  `workspace_id` comes from `DOCUMENT_CATALOG_WORKSPACE_ID` and never appears
  in responses.
- **Associations** link a project to an opaque connector scope
  `(connector_id, scope_kind, scope_value)` with context `roles` and a state:
  `suggested`, `confirmed` or `rejected`. Only `confirmed` associations drive
  resolution and coverage. A scope may be shared by several projects; every
  transition into `confirmed` must name the other projects already confirmed
  for that scope in `acknowledged_shared_with`, checked inside the write
  transaction. Mutations of existing records require `expected_version`.
- **Connector scopes.** Infrastructure adapters implement
  `SourceScopeResolver`, dispatched by `source_type`: GitHub repository files
  (`{owner}/{repo}:{path}`) map to `repo`, Jira issues
  (`{instance}/{PROJECT}:{KEY}`) map to `project_key`. GitHub ProjectV2 issues,
  Google Drive files and documents without a `connector_id` have no scope and
  resolve to no project. Each resolver declares the `scope_kinds` it accepts.
  Associating or confirming a scope is rejected with `project_invalid_input`
  (422) unless `connector_id` is configured (`GITHUB_CONNECTOR_ID`, the GitHub
  or Jira Cloud OAuth connection, or the Jira Data Center state) and its
  connector type accepts `scope_kind`. Removal is never blocked by this check.
- **Components.** A scope kind the connector declares component-forming
  (`repo`) gets one default component (`association_default`, whole-scope
  member) when first confirmed in a project. Operators assign, split and merge
  components with compare-and-swap in one transaction; removing an association
  deletes its members and any component left empty.
- **Path prefixes** are provider-neutral (`domain/project/paths.py`): `""` or
  `seg(/seg)*`, case-sensitive, one trailing `/` dropped; `\`, `.`/`..`,
  empty segments and control characters are rejected. Matching respects
  directory boundaries (`web` never matches `website/x`); the longest prefix
  wins per project, `""` is the fallback; outcomes are `resolved`,
  `unassigned`, `invalid_path` or `ambiguous`.
- **Context coverage** is structural: each context registered by an enabled
  pack is `associated` (a confirmed association lists it as a role) or
  `not_associated`. It says nothing about sync, freshness or evidence. Without
  a registered vocabulary the report is empty and roles must be empty.
- **Suggestions.** `SuggestAssociations` creates `suggested` rows only from
  authoritative provider-declared evidence through `AssociationEvidenceSource`.
  No production source supplies that evidence yet (the Jira connector does not
  fetch development-panel data for associations), so association suggestions
  are not wired or exposed.
- **Transactions.** The SQLite store (`infrastructure/project/sql_store.py`,
  migration `004`) runs each use case in one `BEGIN IMMEDIATE` transaction;
  any failure rolls back every record it touched.

#### Evidence-backed relationships from Jira (#374)

- **Storage.** Migration `010` adds `relationships`, `relationship_evidence`,
  and `relationship_record_watermarks` in the catalog SQLite database. Edge
  identity is `(workspace_id, project_id, subject_token, relation_type,
  object_token)`. Endpoints may be resolved `ArtifactRef`s or
  `UnresolvedKey`s.
- **Canonical direction.** Each provider link is stored once in the link
  type's **outward** direction (for example `PROJ-140 tests PROJ-123`).
  Reads from the object side present the inverse name (`tested_by`). Default
  inverses: `tests`↔`tested_by`, `blocks`↔`blocked_by`, `child_of`↔`parent_of`,
  `relates_to`↔`relates_to`, `affects`↔`affected_by`.
- **Jira link mapping** (config in
  `infrastructure/connectors/jira/link_extractor.py`, not core literals):
  `Tests` / `Test` / `is tested by` → `tests`; `Relates` → `relates_to`;
  `Blocks` / `is blocked by` → `blocks`; `Defect` / `causes` /
  `is caused by` → `affects`; parent and sub-task observations → `child_of`;
  unknown types → `jira:<sanitized_name>`. The configured `XRAY_LINK_TYPE`
  is also mapped to `tests`. Phrase matches are preferred over type names so
  direction stays correct.
- **Locators.** Each observation uses a stable locator within the same field
  and revision, for example
  `field=issuelinks;type=Tests;dir=out;key=PROJ-123`,
  `field=parent;key=PROJ-1`, `field=subtasks;key=PROJ-2`.
- **Transport.** Jira fetch writes versioned JSON under
  `kernector.jira.provider_links.v1` on `SourceDocument.extra`. Sync strips
  all `kernector.*` keys before ingest, fingerprinting, and chunk metadata;
  relationship recording uses the unstripped document. Connector `revision`
  stays the Jira `updated` value so legacy READY rows are not re-embedded;
  listing puts the neutral `kernector.links_fingerprint.v1` on
  `ConnectorDocument.extra` so link-only edits still re-enter the record
  path via the skip/retry watermark compare. A per-document watermark
  (links fingerprint, revision, projects, mapping fingerprint) makes failed
  recording retryable after a successful READY ingest without re-embedding.
- **Reads.** `GET /api/v1/projects/{project_id}/artifacts/{key}/relationships`
  and MCP `core.project_relationships` (default-deny allowlist) return origin,
  verification, freshness, evidence, and each end's contexts. Edges are
  scoped to the observing source's project; they never leak across projects.

#### Context assembly (#673 / #674 / #675 / Feature #377)

- **Use case.** `AssembleProjectContext` (`application/project/assemble_context.py`)
  returns an ephemeral `ProjectContextBundle` for the built-in `answer`
  purpose or a pack-registered purpose. Bundles are never persisted.
- **Purposes / policy (#674).** Packs register `ContextSelectionPolicy` data
  (contexts → evidence roles + weights, assertion rules, optional two-hop
  paths). Selection runs after freshness/dedupe and before the section budget.
  `answer` stays core-owned (no pack redefinition); non-empty `contexts[]`
  narrowing is rejected for `answer`. Unknown purposes fail closed.
- **Context groups.** Budgeted items carry per-context memberships and
  `context_groups` refs; multi-context items are budgeted once.
- **Context status (#675).** Every registered context has exactly one
  `context_status` outcome (ADR 0011 §10.5): `excluded_by_purpose` →
  `not_associated` → `available` → `stale_only` → `unsupported` → `empty`.
  Usable current evidence on any association wins over stale/unsupported from
  others. Per-association rows carry nullable `as_of` / revision and
  `last_sync_outcome`. Stale items remain excluded counts only; status may
  still be `stale_only`.
- **Sync status port (#675).** `SyncStatusPort` reports
  `succeeded` \| `failed` \| `never_run` \| `unknown` per association.
  Composition wires `UnknownSyncStatusAdapter` until #678; adapter failures
  fail closed to `unknown` without inventing timestamps. Failed sync keeps
  the previous successful `as_of` when the port supplies it (ADR 0012 §3).
- **Structural conflicts (#675).** `DetectStructuralConflicts` runs on an
  `AuthorizedEvidenceScope` built after authz, association resolve, freshness
  and purpose policy — not on budget-truncated retrieval alone. Detection is
  deterministic (`detection=structural`): duplicate current anchor key /
  operation id, gated `unresolved_reference`, and provider-declared removal
  vs current deterministic disagreement. Incomplete / truncated / never-
  associated evidence does not emit false conflicts. Shared `Conflict` shape
  (kind, detection, sides[], optional resolution) is reused by #389 (`model`)
  and #438; sides are never dropped or ranked. Ordering and dedupe are
  fingerprint-stable.
- **Resolution labelling (#675 / #331).** Approved memory decisions with
  `review_state=current` that cite every conflicting side identity+revision
  attach `resolution.decision_ids` (all matches, sorted). Partial cites and
  non-current states do not resolve; `pending_challenge` is reserved only.
- **Two-hop paths.** Declared only from matching anchor contexts; second hop
  is listed by midpoint `part_key` and limited to the midpoint's own source.
  Unverified first hops are skipped unless `include_inferred`.
- **Authorization.** Before any lookup, relationship list, retrieval, sync
  status or memory read, composition runs
  `may_access_project(..., "project.read")` over one shared
  `MembershipGrantProjectAccessPolicy`. Denial raises
  `ProjectAccessDeniedError`, mapped to the same sanitized 404
  `project_not_found` as `ProjectNotFoundError` (ADR 0016 §6).
- **Ports.** Injected seams: artifact lookup, one-hop relationship list,
  model-free `RetrieveKnowledgeProtocol` (composition wires plain
  `RetrieveKnowledge` by default; no rewriter / `ChatModel` inside the
  assembler), `TokenCounter` (character-based default), optional
  `ApprovedMemoryPort`, optional `SyncStatusPort`, catalog/index/chunk reads,
  association resolve, and optional `ContextSelectionPolicyRegistry`.
  Component-dependency assembly also injects `list_project_relationships`,
  `components_for_project`, and `component_ids_for`. When scope resolvers are
  wired, descriptors, catalog rows, project associations, and components are
  loaded once per request and reused for every linked file. The dependency
  scan also enters each resolver's ``scan_identity_cache()`` so Drive identity
  lists load once per request.
- **Sections.** `anchors`, `verified_related`, `inferred_related` (only when
  `include_inferred`), `retrieved_evidence`, `approved_memory`, `excluded`
  (counts by reason), `context_status`, `conflicts`, `component_dependencies`,
  and `trace` (steps, counts, budget use, truncated sections, unresolved
  anchors, memory/history status). Every item is marked untrusted and carries
  source reference, revision and association. Approved memory is never filtered
  by context membership (ADR 0011 §10). The bundle never claims completeness.
  `component_dependencies` is a derived read of current cross-component
  relationships (ADR 0011 §11). Each item returns at most eight relationship
  ids plus `relationship_count` for the full total; budget cost uses that
  same bounded citation. Purpose policy and request
  `contexts[]` omit an edge when either endpoint has no allowed context
  (ADR 0011 §10.5). Both endpoints must be current and not `unsupported`.
  Request `excluded` counts stay limited to this request's evidence.
- **Freshness.** `stale` and `removed` edges and non-current revisions are
  excluded and counted; they are not returned as evidence (ADR 0011 §7 as
  accepted for #673). Dependency endpoints also require catalog currentness
  matching the evidence-section `_is_current` check.
- **Budget.** Configurable section weights (defaults: anchors 0.25,
  verified_related 0.25, retrieved_evidence 0.30, approved_memory 0.15,
  inferred_related 0.05), normalized over active sections; equal context
  weights preserve incoming relevance order; budget never exceeded.
  `component_dependencies` uses only leftover budget after the evidence
  sections. A dependency that does not fit is skipped; later items are still
  considered.
- **Composition.** `build_assemble_project_context` in
  `composition/project/assemble.py` binds one `workspace_id`, reuses a caller
  retriever when provided (A5), wires pack selection policies and the unknown
  sync-status stub, and does not expose MCP yet (#677).
- **Rewrite isolation.** `RewriteAndRetrieveKnowledge` forwards every
  `RetrieveRequest` field and skips the rewriter for identifier-only requests.

The responsibilities follow the [layer table](#layers) and its import rules
unchanged:

- `domain/` — project, artifact descriptor, relationship, evidence and outcome
  contracts, plus their ports. No context, relation, kind, purpose or role
  literals, except the built-in `answer` purpose (ADR 0011 decision 3).
- `application/` — association, classification, reconciliation and context
  assembly use cases, reaching storage only through `domain` ports.
- `infrastructure/` — SQLite adapters on the numbered migration runner, and
  connector extractors for artifact descriptors and provider-declared links.
- `packs/software_delivery` — the context vocabulary, classification rules,
  relation types and purpose policies, registered as data.
- `composition/` — wiring, with packs loaded lazily.
- `presentation/` — exposure only through the existing MCP registry and HTTP
  API.

## Error taxonomy

Operational failures cross the port boundary as typed errors so presentation can
show user-safe messages instead of vendor bodies or tracebacks. Adapters raise
fixed, adapter-authored exception text with vendor detail only on `__cause__`.
Presentation does **not** treat that text as display-safe: adapters map
operational types to fixed category sentences (see below). The HTTP adapter under
`presentation/http/` exposes the same failures as
[RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html) Problem Details
(`application/problem+json`) via `problem_from_exception`.

| Exception type | HTTP status | Problem `code` | Detail source |
|---|---|---|---|
| `UploadTooLargeError` | 413 | `upload_too_large` | class-composed sentence naming the byte limit |
| `InputRejectedError` | 422 | `invalid_query` | boundary-authored message |
| `ApplicationValidationError` | 500 | `operational_error` | fixed operational sentence |
| `DomainValidationError` | 500 | `operational_error` | fixed operational sentence |
| `InsufficientEvidenceError` | 422 | `insufficient_evidence` | fixed sentence |
| `ConfigurationError` | 500 | `configuration_error` | fixed sentence |
| `ConfigurationBoundaryError` | 500 | `configuration_error` | fixed sentence (marker; prefer concrete subclasses) |
| `MissingProviderCredentialsError` | 500 | `missing_provider_credentials` | fixed sentence |
| `OllamaNotConfiguredError` | 409 | `ollama_unconfigured` | fixed sentence |
| `ToolRunFailedError` | 500 | `tool_failure` | fixed tool sentence |
| `ProviderAuthError` | 502 | `provider_auth_failed` | curated auth remediation |
| `ProviderCreditsError` | 502 | `provider_credits_exhausted` | curated credits remediation |
| `ProviderModelUnavailableError` | 502 | `provider_model_unavailable` | curated model remediation |
| `ProviderRateLimitError` | 502 | `provider_rate_limited` | curated rate-limit remediation |
| `ProviderTimeoutError` | 502 | `provider_timeout` | curated timeout remediation |
| `ProviderNetworkError` | 502 | `provider_network_error` | curated network remediation |
| `ProviderError` (and other subclasses) | 502 | `provider_error` | fixed provider sentence; on Software Delivery tool-run paths, `PackSoftwareDeliveryChat` re-wraps into `ToolRunFailedError` (500 `tool_failure`) so vendor text never reaches the chat bubble |
| `ToolFailureError` | 500 | `tool_failure` | fixed tool sentence |
| `VectorStoreError` | 500 | `store_error` | fixed operational sentence |
| `KnowledgeLoadError` / document wraps | 500 | `operational_error` | fixed operational sentence |
| other | 500 | `internal_error` | fixed internal sentence |

Client request-shape failures remain **422** via Pydantic /
`problem_from_validation_errors` (schema-authored field pointers). Plain
`ApplicationValidationError` / `DomainValidationError` that reach
`problem_from_exception` are treated as internal contract violations (same fixed
operational sentence as the presentation ``DomainValidationError`` mapping). The
`InputRejectedError` subtree is the carve-out: caller-attributable refusals map
to 4xx with boundary-authored (or class-composed) detail.

| Category | Type | Layer | Meaning |
|---|---|---|---|
| validation | `ApplicationValidationError`, `UnknownPromptError`, `UnknownDocumentError` | application | Contract / input reject |
| validation | `InputRejectedError`, `UploadTooLargeError` | application | Caller-attributable refusal (4xx) |
| outcome | `InsufficientEvidenceError` | application | Grounded use case; no retrieval hits cleared the relevance threshold |
| validation | `DomainValidationError` | domain | Domain invariant violation |
| config | `ConfigurationError` | application | Missing/invalid environment at composition |
| config | `ConfigurationBoundaryError` | domain | Marker base for typed config failures; prefer concrete application subclasses |
| config | `ChatConfigError`, `OllamaConfigError`, `EmbeddingConfigError`, `QueryRewriteConfigError` | infrastructure | Adapter construction; mapped to `ConfigurationError` / `MissingProviderCredentialsError` / `OllamaNotConfiguredError` |
| provider | `ProviderError` | domain | LLM / embedding / rewrite runtime failure |
| provider | `ProviderAuthError`, `ProviderCreditsError`, `ProviderModelUnavailableError`, `ProviderRateLimitError`, `ProviderTimeoutError`, `ProviderNetworkError` | domain | Actionable subclasses of `ProviderError` from chat/rewrite adapters |
| provider | `QueryRewriterError` | domain | Subclass of `ProviderError` for blank/unusable rewrite content |
| provider | `QueryRewriteFailure` | application | Subclass of `ProviderError` wrapping `QueryRewriterError` |
| store | `VectorStoreError` | domain | Vector-store read or write failure |
| store | `ChromaStoreError` | infrastructure | Subclass of `VectorStoreError` |
| tool | `ToolArgumentValidationError` | domain | Invalid tool arguments before execution (`DomainValidationError`) |
| tool | `ToolFailureError` | domain | Tool invocation failure after valid arguments |
| ingest / documents | `IngestFailure`, `DocumentManagementError`, `Partial*Failure` | application | Upload / catalog mutation failures |
| corpus / catalog / extract | `CorpusLoadError`, `CatalogError`, `DocumentExtractionError` (+ subclasses) | infrastructure | Adapter I/O for seed, catalog, file extract |
| composition | `KnowledgeLoadError`, `DocumentUploadError`, `DocumentOperationError`, `PartialDocumentOperationError` | composition | Presentation-facing wraps of infrastructure / adapter failures |

**Empty / below-threshold retrieval is not an error.** `AskKnowledge` returns
`AskResponse(answer=INSUFFICIENT_KNOWLEDGE_ANSWER, citations=(), run=RunMeta(...))`
with `outcome="insufficient"` and does not call the model.

HTTP / Next.js ask mapping uses a **fixed type → message map** (shared
category sentences in `presentation/failure_messages.py`; Next.js
`classifyFailure` for wire status). Exception type alone is never treated as
proof that `str(error)` is safe. When execution starts, failures also set
sanitized `RunMeta` on the response (`request_id`, `outcome="error"`,
`error_type` only — never exception text). Pre-execute construction failures
leave `run=None`. Structured operation logs may use `error_type` for a
sanitized category and `exception_type` for the exception class name when both
are needed (see README observability).

| Caught type | User-facing message | `drop_user_turn` |
|---|---|---|
| `ApplicationValidationError` | boundary-authored `str(error)` | yes |
| `ProviderError` (incl. actionable subclasses, `QueryRewriterError`, `QueryRewriteFailure`) | fixed / curated provider sentence by type | no |
| `ToolFailureError` | fixed tool sentence | no |
| `VectorStoreError`, `DomainValidationError`, other `RuntimeError` | fixed operational sentence | no |

Technical and vendor detail may remain on `__cause__` (and in logs); it must
not reach the UI. Collapsed **Run details** in Next.js chat reads only typed
`RunMeta` fields (see README); it never parses logs.

**Raise messages never carry the rejected value.** This holds for every
exception raised under `domain/`, `application/`, `packs/`, and
`presentation/` — validation types (`DomainValidationError`,
`ApplicationValidationError`, and their pack-local subclasses),
`ToolFailureError`, and bare `ValueError` alike. A message names the field
and the expected shape only. Where the value's type is the point, name the
type (`got {type(value).__name__}`).

The rejected value itself may be printed in two cases:

1. A bound was exceeded and a *preceding branch in the same function* has
   already proven the value is an `int` or a `float`. If a single `if` fuses
   the type check and the bounds check, split it — do not print the value
   from a branch that can also fire on a wrong type.
2. A *count* of rejected items (`{len(unknown)}`) together with a display of
   the *allowed* set. A count is not the value.

Container interpolation is the same leak as `{value!r}`: a list's `__str__`
*is* its `__repr__`, so `f"{sorted(unknown)}"` is byte-identical to
`f"{sorted(unknown)!r}"` and prints every untrusted key. Name the allowed
set from a module-level `*_DISPLAY` constant instead:

```python
_ALLOWED_KEYS = frozenset({"target", "evidence"})
_ALLOWED_KEYS_DISPLAY = str(sorted(_ALLOWED_KEYS))  # hoist: source is a constant

raise Error(
    f"unknown argument keys: {len(unknown)} not in {_ALLOWED_KEYS_DISPLAY}"
)
```

The hoist is safe because the source is a frozen module constant, not caller
or model input. Do not pre-stringify an untrusted collection to satisfy the
scan.

`test/architecture/test_safe_validation_messages.py` (via `raise_scan.py`)
catches repr-equivalent forms mechanically — `{v!r}`, `{v!a}`, `{repr(v)}`,
`{sorted(x)}`, `{str(sorted(x))}`, `"%r" % v`, `"{}".format(sorted(x))`,
`str.join` of a non-constant, and the same forms on a `from` cause or
inside an exception `__init__`. Forms that still need review: plain
`{value}` / `str(v)` / `"%s" % v` / `"{}".format(v)` on a dataclass;
hoisted messages (`msg = f"...{v!r}"; raise Error(msg)`); and
class-composed messages that interpolate caller text into
`super().__init__` without a repr form the scan can see.

A line may opt out with a trailing `# noqa: raise-scan` comment, but only after
adding the module path to `_NOQA_ALLOWLIST` in
`test/architecture/test_safe_validation_messages.py` — suppressions outside that
inventory fail CI.

The scan is name-agnostic on purpose: it inspects every `raise` in the scanned
directories rather than a list of exception names. A name list exempts each
subclass added later — `packs/software_delivery/errors.py` alone defines five
`DomainValidationError` subclasses — and every indirection such as
`raise error_type(...)` where `error_type` is a parameter.

## Architecture tests

Automated AST checks under `test/architecture/` and
`test/domain/test_domain_boundaries.py` fail when a layer imports a forbidden
package, and when a `domain/`, `application/`, `packs/`, or `presentation/`
raise embeds a repr-equivalent form
(`test/architecture/test_safe_validation_messages.py`).

Those checks remain valid for today’s Python tree. FastAPI / uvicorn / starlette
may appear only under `presentation/http/**` and `presentation/mcp/**`. The
`mcp` SDK may appear only under `presentation/mcp/**`. Presentation adapters
(`http`, `cli`, `mcp`) are mutually isolated. The local OpenAPI
contract-drift check is owned by
[#127](https://github.com/mahmoudazaid/Kernector/issues/127)
(`cd web && npm run api:check`); dual-stack PR CI
([`.github/workflows/ci.yml`](.github/workflows/ci.yml),
[#128](https://github.com/mahmoudazaid/Kernector/issues/128)) runs the same
check. Feature-migration readiness:
[docs/migration-readiness.md](docs/migration-readiness.md).

## MCP Streamable HTTP adapter (`presentation/mcp`)

Issue [#320](https://github.com/mahmoudazaid/Kernector/issues/320): one shared
Kernector MCP server exposes `core.search_knowledge` (bounded untrusted
evidence + citations; no LLM ask) and the read-only `core.project_list`
(projects and their confirmed associations, #372). Pack tools are contributed via
`build_mcp_tools()`; Test Design (#338) and the read-only project technology
profile (#387 Phase A, `software_delivery.project_profile`) are included when
the Software Delivery pack is enabled. Coding assistants remain
the agents; Kernector supplies evidence and allowlisted tools.

- Transport: low-level `mcp.server.Server` Streamable HTTP at `/mcp`, plus
  public `/healthz`.
- Auth (#324): per-profile bearer tokens (SHA-256 hashed at rest) resolved into
  `McpCallerContext(workspace_id, profile_id, project_id, allowlist)`. The
  legacy shared `MCP_AUTH_TOKEN` / env `MCP_TOOL_ALLOWLIST` path is **removed**.
  This is **not** full MCP OAuth 2.1. `MCP_ALLOWED_HOSTS` is required; missing
  Origin is allowed, present Origin must match `MCP_ALLOWED_ORIGINS`.
- Admin management (#324): `ADMIN_API_TOKEN` protects `/api/v1/admin/mcp/*`
  (fail closed when unset). The web Admin UI at `/settings/mcp` proxies through
  Next.js BFF routes so the browser never holds the admin credential. HTTPS is
  required for remote deployments. System AI Settings RBAC is #36
  (`system.settings.manage`, ADR 0016); MCP admin routes still use
  `ADMIN_API_TOKEN`. End-user auth is #182 (ADR 0013).
- Isolation (#324): tools that cannot enforce project scope (notably
  `core.search_knowledge` until #257) are not allowlistable and are rejected on
  invoke. `core.project_list` filters to the caller’s trusted `project_id`.
- Chat `build_tools()` registers Drive export and Xray test creation (from
  drafts and from files) when their collaborators are wired, and the
  read-only test file preview whenever the pack is enabled; MCP `build_mcp_tools()` is the pack seam.
  Drive export is never auto-exposed on MCP.
- Side-effect tools ([ADR 0010](docs/adr/0010-mcp-side-effect-tools-shared-registry-hitl.md)):
  `invoke_authorized` runs authorization → argument validation →
  `ToolApprovalPolicy` (the chat policy) → approval gate → `Tool.run`. The
  gate is presentation-owned form elicitation: a mid-call
  `elicitation/create` before protocol 2026-07-28, and an
  `InputRequiredResult` round trip bound to the exact tool name and arguments
  from 2026-07-28 on. No gate, a failing gate, or a client without
  elicitation returns `approval_required`; decline/cancel returns
  `approval_declined`; the tool never runs. Read-only tools never reach the
  approval projection or the gate. A tool may offer an optional
  `approval_hints(arguments)` (read via `getattr`) for a safe prompt.
- Xray test creation (#199): `software_delivery.create_xray_tests` is the same
  pack tool class as chat, contributed with a workspace-bound
  `XrayMcpBinding` (`composition/xray_export/mcp.py` owns the pydantic
  schemas) only when `XRAY_DEPLOYMENT` is configured.
- Project technology profile (#387 / #429):
  `software_delivery.project_profile` is a read-only, role-neutral MCP tool
  over client-supplied evidence (`evidence` groups with optional component
  labels; `project_id` rejected until Phase B). Pack logic lives in
  `packs/software_delivery/project_profile/` (detectors, intake, aggregation,
  fingerprint, extractors, optional `#298` step-source adapter); composition
  owns schemas and the workspace-bound binding
  (`composition/mcp/project_profile.py`). Detectors cover Python/Node
  manifests, Playwright, Pytest, Cypress, Selenium, JUnit, TestNG, Appium,
  Cucumber (complementary `bdd_framework`, does not compete with execution
  frameworks such as Playwright/Cypress), Robot Framework, Gherkin
  specification syntax, and delivery via stdlib only — no model calls, no
  YAML libraries, no MCP schema change when adding detectors. Framework-neutral
  aggregation uses pack-internal emission roles (`library` / `framework` /
  `runner` / `bdd_framework`) and suite-ownership keys. Access is
  allowlist-only; no human approval (ADR 0010).
- Test file preview (#396): `software_delivery.preview_test_file_scenarios`
  is contributed whenever `software-delivery` is enabled, with composition
  (`composition/xray_export/test_file_preview.py`) owning the strict schemas
  and tag binding. It is read-only (no approval). Its typed
  `TestFileValidationError` subclasses `TrustedToolValidationError`, whose
  fixed `safe_message` (`path:line: reason`, path sanitized) is the only
  tool-raised validation text `_failure` passes through; every other
  `ToolArgumentValidationError` stays the generic "Invalid tool arguments".
- Xray tests from files (#397):
  `software_delivery.create_xray_tests_from_files` is one pack tool class on
  chat and MCP, contributed with an `XrayFileCreateBinding`
  (`composition/xray_export/test_file_create.py` owns the strict schemas)
  only when `XRAY_DEPLOYMENT` is configured. Every call, `dry_run` included,
  needs approval; the prompt names the destination project and host and lists
  capped scenario names (`ApprovalHints.item_titles`). The read-only
  `software_delivery.xray_target` is contributed with it and reports the
  configured destination after checking the project.
- Xray test updates from files (#398):
  `software_delivery.update_xray_tests_from_files` shares the same binding
  (strict schemas in `composition/xray_export/test_file_update.py`) and the
  same approval rule, `dry_run` included. A dry run reports `WOULD_UPDATE`.
- Xray key write-back (#399): `software_delivery.write_xray_keys_to_files`
  is contributed with the preview's `TestFilePreviewMcpBinding` (strict
  schemas in `composition/xray_export/test_file_writeback.py`) whenever
  `software-delivery` is enabled. It is pure (no approval) and fails with the
  same trusted `path:line: reason` messages as the preview.
- Pull Xray tests into files (#400):
  `software_delivery.pull_xray_tests_to_files` shares the `XrayFileCreateBinding`
  (strict schemas in `composition/xray_export/test_file_pull.py`) when
  `XRAY_DEPLOYMENT` is configured. It needs HITL approval; new paths are
  suggestions (`XRAY_NEW_FILE_NAME_TEMPLATE` / optional `new_file_paths`) and
  existing story-tagged inventory files win over new files. `dry_run` returns
  planned statuses without file proposals.
- Work item configuration discovery (#410): the single read-only tool
  `software_delivery.discover_work_item_configuration` takes a required
  `context` (`project`, `create`, `edit`, `transition`) and is contributed
  with a `work_item_config_binding` whenever `software-delivery` is enabled.
  It needs no approval and is also usable by read-only callers. Boundaries:
  - `application/work_items/` (not `domain`) owns the neutral models
    (`provider_key`, `display_name`, `kind`, `supported_operations`, opaque
    `provider_metadata`), the `WorkItemConfigurationDiscovery` and
    `WorkItemAccessAuthorizer` ports, and `DiscoverWorkItemConfiguration`:
    context dispatch, workspace membership + project authorization,
    owning-project resolution for `edit`/`transition` before any metadata
    call, and failure normalization into seven distinct types (unsupported
    capability, missing configuration, permission denied, rate limited,
    connection failed, temporarily unavailable, not found). A failed
    discovery is never downgraded to empty or unsupported; supported-empty
    and unsupported are separate `Section.supported` states.
  - `infrastructure/connectors/jira/` holds the shared helpers extracted from
    Xray: `meta_paging.py` (Data Center `values`/`isLast` and optional Cloud
    `nextPageToken` for listings that use them; Cloud createmeta pages via
    `issueTypes`/`fields` with `startAt`/`total`; bare-array assignable
    search that advances by `maxResults` on Cloud through Atlassian's
    1,000-user window so a short or empty page is not treated as terminal),
    `meta_fields.py` (createmeta/editmeta/transition
    field parsing) and `work_item_meta.py` (read-only Cloud/Data Center
    reader). Xray Server keeps only its Manual/Cucumber mappings (#402 owns
    Xray-specific discovery). Infrastructure cannot import `application`, so
    `composition/jira/work_item_config.py` adapts the reader to the port;
    Hub refresh/`JiraConnectorError` failures map to `connection_failed`,
    and assignable-user `ConnectorAuthError` maps to `permission_denied`
    without wiping the workspace OAuth grant. Cloud OAuth requests
    `read:jira-user` for assignable search.
  - Composition resolves edition, site, credentials and project selection
    only from the trusted Hub workspace row (#496); a project is authorized
    when it is in the workspace's saved Jira selection and the caller has an
    active membership. `composition/mcp/work_item_config.py` owns the strict
    schemas: `workspace_id` and any other unknown argument are rejected, and
    the workspace always comes from the authenticated MCP caller.
  - Assignable users are always project-scoped, searchable, and bounded
    (`truncated` marks a budget stop; never an unmarked partial list).
  - Investigation limits: the external `@atlassian-dc-mcp/jira` server hit
    HTTP 429 against Data Center and no Cloud MCP server was exercised, so
    there is no runtime dependency on either. REST shapes are covered by
    offline contract tests only (`test/composition/work_item_config_contract/`);
    live Cloud/DC verification is not claimed.
- Work item creation contract (#648 / Feature #610): provider-agnostic create
  models, a pure validator, ports, and metadata sources live in
  `application/work_items/` (`create_models.py`, `create_validator.py`,
  `create_ports.py`, `create_metadata.py`, `create_native_source.py`). No
  provider writes, AI, or MCP create tools ship in this Story.
  - `CreateWorkItemPayload` is deeply immutable and carries
    `execution_mode` (`kernector_managed` | `client_mediated`). Caller
    identity stays on `WorkItemCaller`. Field values map only to the #410
    kinds Kernector actually emits; other kinds surface as
    `unsupported_field_kind`.
  - `CreateMetadata` is a single normalized document (project + create
    sections, provenance `native_discovery` | `client_supplied`, capability
    flags). Provenance is set by the code path, never read from input.
    Native path: `NativeCreateMetadataSource` calls
    `DiscoverWorkItemConfiguration` and `map_native_create_metadata`; every
    #410 failure class propagates unchanged. Client path:
    `parse_client_supplied_create_metadata` (versioned `v1`, byte/depth/
    collection caps, strict key allowlist).
  - `validate_create_payload` is pure and collects every issue (stable
    order). `kernector_managed` against `client_supplied` metadata is
    rejected. `CreateOutcome.created` requires identifier +
    `verification_source`; `is_verified_success` is true only for `created`.
    `client_reported` is never success. #649 may refine client-mediated
    handoff details later.
  - Create errors are a separate taxonomy from discovery
    (`WorkItemCreateError`). `application/work_items/tool_errors.py`
    `to_tool_failure` is the single map for #410 and create errors into the
    domain tool taxonomy; MCP discovery `_tool_failure` delegates to it.
- Prompts and instructions: the server sends fixed, tool-neutral
  `instructions` (clients read files themselves and send exact text). A tool
  may carry an optional `mcp_prompt` (`McpToolPrompt`, read via `getattr`);
  `prompts/list` and `prompts/get` expose it only while that tool is
  effective for the caller, and reject unknown prompts and non-printable or
  over-long arguments with fixed messages. `presentation/mcp` stays pack-unaware.
- Effective tools = contributed ∩ enabled packs ∩ profile allowlist ∩
  isolation-safe tools (#324), with an
  authenticated caller. Denied tools are absent from `tools/list`, and
  invoking them returns one identical `tool_unavailable` payload.
- Test Design (#338): `software_delivery.test_design_{start,get,confirm,generate}`
  live in the pack (stdlib + `domain` only) over `TestDesignWorkflow` and
  `TestDesignMcpBinding` Protocols. Composition
  (`composition/mcp/test_design.py`) owns the pydantic argument/result schemas
  and projection, adapts the existing `TestDesignFacade` bound to
  `DOCUMENT_CATALOG_WORKSPACE_ID` and the workspace GitHub grant, and
  `composition/mcp/wiring.py` passes the binding only when `software-delivery`
  is enabled. `presentation/mcp` stays Test-Design unaware.
- Framework-aware generation (#368): after #300 cases exist, clients call
  `software_delivery.test_design_confirm_profile` with the same client-supplied
  project-profile evidence used for `software_delivery.project_profile`, then
  `software_delivery.test_design_generate_fw`. Composition
  recomputes the #387 profile and compares `profile_fingerprint` before
  storing a bounded `FrameworkSelection` on the draft (schema v7). MVP
  generation supports `robot_framework` only; other confirmed frameworks
  return typed `unsupported_framework`. `test_type=cucumber` remains Gherkin
  BDD meaning, not a Cucumber runtime. Draft `client_evidence_text` is issue
  evidence only and is never treated as project-profile evidence.
- Client-supplied evidence (#355): `software_delivery.test_design_start_from_text`
  (separately allowlisted) calls `TestDesignFacade.create_draft_from_content`,
  which never touches the source registry. The pack renders the supplied
  fields once into one canonical text (`test_design/client_evidence.py`),
  budgets it, and persists it on the draft as `client_evidence_text` with
  `evidence_origin: client_supplied` (draft schema v6+; v1–v5 decode as `live`;
  v6 and v7 retain client evidence fields).
  Confirm and generate read evidence through `_evidence_for(draft)`: stored
  text for client-supplied drafts, a live re-fetch otherwise, both hashed by
  the shared `evidence_fingerprint`. `client_evidence_text` is internal and is
  not on `TestCoverageDraftView`; MCP results expose only `evidence_origin`.
- Tool failures stay transport-neutral (`domain.errors` subclasses of
  `ToolFailureError`, e.g. `ToolTargetNotFoundError`). Only
  `composition/mcp/tool_registry.py` maps exact types to the safe wire codes
  `not_found`, `version_conflict`, `evidence_changed`, `source_not_connected`,
  `insufficient_evidence` and `unsupported_source` (no registered Test Design
  source accepts the locator, #361) with fixed messages; validation stays
  `validation_error` and anything else is `internal_error`.
  `ToolSourceProviderMismatchError` (the chosen provider rejects a locator
  another registered source accepts, #356) maps to `validation_error` with a
  fixed "retry with that provider" message and no hint.
  `source_not_connected` also sends `legacy_code: github_not_connected` for
  one release (#351); clients should match on `code`.
  A tool may set an optional MCP-only `failure_hints` attribute (read via
  `getattr` like `output_schema`, not on the `Tool` port) mapping a safe code
  to `(required_tool_id, hint)`; the registry adds the fixed `hint` only when
  that tool is contributed and effective for the caller (#361).
- Test Design sources (#351): `TestDesignFacade` and the chat handoff are
  source-neutral and resolve providers through `TestDesignSourceRegistry`
  (`composition/test_design/sources.py`). `container.build_test_design_sources`
  always registers `GitHubTestDesignSource`
  (`composition/test_design/github_source.py`) and, when Jira Data Center mode
  is on, `JiraDataCenterTestDesignSource`
  (`composition/test_design/jira_data_center_source.py`, #353). Each is the only
  code aware of its provider in Test Design, owns its own construction
  defaults, and translates reader errors before they reach the facade. A blank/unknown provider is `validation_error`; a
  known `SourceType` with no registered source is unavailable. Drafts store an
  authoritative `source_provider` (distinct from `source_reference.source_type`);
  pre-v5 drafts derive it from the stored `source_type`. Missing credentials
  raise `SourceNotConnectedError` (`GitHubNotConnectedError` is a subclass, so
  HTTP still answers `github_not_connected` for GitHub).
- Source contract (#352): every source must raise only neutral errors:
  `SourceNotConnectedError` (no usable grant), `SourceReauthorizationRequiredError`
  (grant rejected; `GitHubReauthorizationRequiredError` subclasses it, so HTTP
  keeps `github_reauthorization_required`), `SourceItemNotFoundError` (HTTP
  `connector_not_found`), `InsufficientEvidenceError`, and
  `TestDesignValidationError`. `test/composition/test_design/source_contract/`
  runs one offline suite per registered harness. A new provider needs only
  a `SourceContractHarness` added to `CONTRACT_HARNESSES`.
- Retired scaffolding tools (#285) are **not** revived for MCP.
- Out of scope here: consuming remote MCP (#184), full MCP OAuth, multi-user
  RBAC (#36/#182), solving #257 retrieval isolation, live provider tools
  (#326/#327), `kernector_ask`.

```bash
ADMIN_API_TOKEN=… MCP_ALLOWED_HOSTS=127.0.0.1:8100 \
  DOMAIN_TOOL_PACKS=software-delivery \
  DOCUMENT_CATALOG_WORKSPACE_ID=… \
  uv run uvicorn presentation.mcp.app:app --port 8100
# Create profiles + allowlists via Admin UI or /api/v1/admin/mcp/profiles
```

Run only the architecture boundary tests:

```bash
uv run pytest test/architecture test/domain/test_domain_boundaries.py
```

A full suite run includes those checks:

```bash
uv run pytest
```
