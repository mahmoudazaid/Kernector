# ADR 0020: Citation navigation

## Status

Accepted — [#334](https://github.com/mahmoudazaid/Kernector/issues/334)
(2026-12-12). Story A under Feature
[#695](https://github.com/mahmoudazaid/Kernector/issues/695). Decisions D1–D10
and the [#273](https://github.com/mahmoudazaid/Kernector/issues/273) boundary
are locked here. Dependent Stories [#696](https://github.com/mahmoudazaid/Kernector/issues/696)–[#704](https://github.com/mahmoudazaid/Kernector/issues/704)
may proceed against this Accepted ADR once it is merged. Explicit Story A
approval for the #334 AC 1 gate is **merging PR #708** (this document's
acceptance vehicle); do not treat COMMENT reviews on the PR as that gate.

ADR numbering: [ADR 0018](0018-client-mediated-work-item-execution.md) is
reserved by PR #668. [ADR 0019](0019-shared-operation-progress.md) is Accepted.
This decision is **0020**.

## Context

RAG answers already emit application
[`Citation`](../../application/contracts.py) values (reference, optional quote /
chunk index / workspace stamp) via `build_citations`. There is no shared
contract for precise in-document location, canonical open URI, navigation
status, source revision, or parent-resource fallback. Downstream Stories under
Feature #695 need one locked shape before resolvers, URL trust, extraction,
previews, and Chat/MCP wire projections land.

Constraints from existing decisions:

- Domain-agnostic core ([ADR 0001](0001-domain-agnostic-knowledge-foundation.md))
  — no pack/provider types in citation contracts.
- Settings / public base URL policy ([ADR 0005](0005-consolidate-runtime-contract-on-settings.md))
  — named for URL construction Stories; no settings change here.
- Workspace scope ([ADR 0006](0006-workspace-scope-identity.md)) on citations
  and parent references.
- Group by concern ([ADR 0008](0008-group-modules-by-concern.md)) — migrate
  grandfathered `application/citations.py` into an `application/citations/`
  package and shrink the root allowlist.
- MCP shared surface ([ADR 0010](0010-mcp-side-effect-tools-shared-registry-hitl.md))
  — wire projection deferred.
- Parent-resource relationship shape ([ADR 0011](0011-project-intelligence-foundation.md)).
- Revision / fingerprint vocabulary ([ADR 0012](0012-document-identity-fingerprints-sync-state.md)).
- Browser / session auth ([ADR 0013](0013-local-user-auth-and-preferences.md))
  for preview flows.
- Trusted workspace context ([ADR 0014](0014-trusted-workspace-context.md)).
- Workspace-scoped retrieval consumers ([ADR 0015](0015-workspace-scoped-vector-lexical.md)).
- Permission / auth result vocabulary ([ADR 0016](0016-permission-catalog-and-rbac.md)).
- Governance trigger ([ADR 0017](0017-architecture-governance-and-extension-standards.md)).

[#334](https://github.com/mahmoudazaid/Kernector/issues/334) delivers **ADR +
shared application contracts only**. No HTTP, MCP, or OpenAPI changes. No new
format parsers. Runtime security, extraction, and wire projections are Gaps
owned by later Stories.

## Decision

### D1. Resolver ownership and port

Application defines a `CitationResolver` port under `application/citations/`
(protocol / ABC). Composition provides the sole implementation. Chat and MCP
must call the shared port — no parallel resolvers in presentation or MCP.

**#334 delivers:** port shape + this ADR text only (no concrete resolver).

**Enforcement:** `test/architecture/test_citation_boundaries.py` scans
`presentation/`, `composition/`, `infrastructure/`, and `packs/` and fails on
any class whose name contains `CitationResolver` or that defines
`resolve(self, citation, ...)`. The sole allowed concrete implementation path
is `composition/citations/resolver.py` (created by #696); until that file
exists, no outer-layer class may satisfy either pattern. Concrete resolver
behaviour → Gap [#696](https://github.com/mahmoudazaid/Kernector/issues/696).

### D2. Trusted provenance

`title`, `canonical_uri`, `location`, `source_revision`, `parent_source`, and
navigation facts come only from parser / connector / catalog / trusted pipeline
provenance. They are **never** LLM-generated or LLM-inferred.

**Enforcement:** this ADR + [ARCHITECTURE.md](../../ARCHITECTURE.md); contract
tests reject invalid shapes. Producer compliance → Gaps
[#698](https://github.com/mahmoudazaid/Kernector/issues/698) /
[#700](https://github.com/mahmoudazaid/Kernector/issues/700) /
[#696](https://github.com/mahmoudazaid/Kernector/issues/696). Evaluation
fixtures must not invent locations via model output.

### D3. Location provenance interface and multi-location derivation

**Location-provenance interface** (shape locked here; module + producers →
[#698](https://github.com/mahmoudazaid/Kernector/issues/698) /
[#699](https://github.com/mahmoudazaid/Kernector/issues/699) /
[#700](https://github.com/mahmoudazaid/Kernector/issues/700)):

- Port name: `LocationProvenance` under `domain/citations/` (no provider,
  format, pack, LLM, or framework vocabulary). The seven closed location types
  live in `domain/citations/location.py` so infrastructure parsers/adapters
  and knowledge carriers can attach locations without importing `application`
  (ARCHITECTURE layer gates). `application/citations/location.py` re-exports
  those types for `Citation` / contracts.
- A producer supplies **exactly one** of:
  1. **Segments:** an ordered sequence of
     `(start_offset, end_offset, location)` over the extracted text, where
     offsets are `int` **character** indexes into that text (Python `str`
     code-point offsets; same unit as `len(text)` / slicing),
     `0 <= start < end <= len(text)`, segments are non-decreasing by `start`,
     and each `location` is one of the seven closed types; or
  2. **Line-addressable declaration:** the whole text maps 1:1 to source
     lines, so chunkers may derive `line_range` from character offsets without
     per-span locations.
- Invalid / out-of-bounds / unknown-type provenance is rejected at the
  boundary; the document still ingests with no locations and a safe recorded
  reason. Empty / absent provenance is valid (today's behaviour).
- Provenance comes only from parsers and adapters — never from LLM output
  (D2).

**TXT heading rule** (producer rule for #699):

- A TXT document yields `section` locations **only** when it contains
  ATX-style Markdown headings matching `^#{1,6}\s+\S` (CommonMark ATX).
  Each such heading becomes a `section` whose `heading` is the text after the
  `#` markers (trimmed).
- Plain TXT without ATX headings yields **no** location provenance.
- Do **not** invent sections from blank lines, numbering, or underlines.

**Display rule** for a single `Citation.location`:

1. A citation may carry **at most one** display `location`.
2. Set `location` **only** when that single location **fully covers** the cited
   content for the chunk / quote.
3. If the chunk spans multiple non-equivalent locations, or no single location
   can represent the complete cited content → set `location=None`. Do **not**
   pick one location as if it were precise evidence.
4. Safe degradation when accurate location cannot be determined: `location=None`;
   if `navigation` is supplied, prefer `source_only` with reason
   `not_resolvable` (or `legacy_ingest` when ingest lacked offsets) — structural
   rules in D6 still apply.
5. Contiguous same-type merges are owned by extraction Stories; until then,
   incomplete coverage ⇒ omit location.

**Never** use an LLM to invent or complete locations.

**Enforcement in #334:** unit tests for degradation invariants (accept
`location=None`; do not treat incomplete multi-span as a precise single
location). Interface module, contract suite, producers, and persistence →
Gap #698 / #699 / #700.

### D4. URL trust policy

**Decision (locked here; runtime → [#697](https://github.com/mahmoudazaid/Kernector/issues/697)
/ [#702](https://github.com/mahmoudazaid/Kernector/issues/702)):**

- **Port:** `CitationUrlPolicy` in the application layer. Every candidate
  citation / preview / external URL goes through this port (resolver #696,
  auth/redaction #697, absolute hosted links #702). Composition wires the
  sole implementation.
- **Allowed schemes:** `https` and `http` only. Reject `javascript:`,
  `data:`, `file:`, and every other scheme.
- **Trusted hosts:** derive from existing connector and deployment
  configuration — the GitHub host, the configured Jira Cloud site or Data
  Center base URL, and the Kernector public application base URL from #702
  when set. Do not add a separate host registry unless a later ADR requires
  one. Host checks compare canonicalized URLs (case, IDN/punycode, ports,
  encoding, backslash tricks).
- **Secrets:** reject userinfo, credentials, tokens, session ids, and signed
  secrets in URLs. No outbound fetch of citation URLs.
- **GitHub Markdown plain view:** commit-pinned GitHub Markdown file URLs use
  GitHub's plain view by appending the `plain=1` query parameter so line
  anchors resolve against source text rather than rendered HTML (#696).

**#334 stores** opaque `canonical_uri` strings after non-blank / length
validation only — **no** scheme checks, DNS, or allowlists in this Story.

### D5. Public application base URL

Preview / external absolute URLs use the configured public application base URL
(ADR 0005 / settings). The setting itself must validate to D4 scheme rules
(`https` / `http` only). Named here; **not implemented** in #334.

**Gap → #697 / #702.**

### D6. Navigation status, reason, URI, location

Closed statuses: `available` | `source_only` | `unavailable` | `unsupported`.

Closed reasons (required when status ≠ `available`): `missing_uri` |
`unauthorized` | `deleted` | `unsupported_format` | `legacy_ingest` |
`not_resolvable`.

**Structural contract matrix** (validated in #334; raises
`ApplicationValidationError`):

| status | reason | canonical_uri on Citation | location | Notes |
| --- | --- | --- | --- | --- |
| `available` | must be `None` | must be non-blank `str` | optional | URI necessary for `available`, **not** sufficient for authorization |
| `source_only` | required | optional / may be `None` | optional / often `None` | Identity known; precise nav incomplete |
| `unavailable` | required | optional | optional / usually `None` | e.g. `unauthorized`, `deleted`, `not_resolvable` |
| `unsupported` | required (`unsupported_format`) | optional | optional / usually `None` | |

Additional structural rules:

- Unknown status / reason → reject.
- `available` + any reason → reject.
- Non-`available` + `reason is None` → reject.
- `available` + missing / blank `canonical_uri` → reject.
- Presence of `canonical_uri` alone must **not** coerce status to `available`.

**Runtime authorization (not #334):**

- Structural `available` does **not** imply the caller is authorized to open
  the URI.
- Unauthorized, unresolved, and legacy sources: producers / resolvers set
  status / reason accordingly; enforcement and redaction → Gap #697.
- Distinguish contract validation (`ApplicationValidationError`) from runtime
  auth denial (RBAC / #697).

### D7. Preview and browser authentication

External link / preview flows use existing browser session & OAuth patterns
(ADR 0013). Named here; **no UI / auth code** in #334.

**Kernector-hosted location encoding:** Hub login redirect keeps only path and
query (`web/middleware.ts`). Kernector-hosted citation / preview links
**must** carry the cited location in **query parameters**, never in URL
fragments. Shared parameter names for #696 / #701 / #702:

| Parameter | When present |
| --- | --- |
| `location_type` | One of the seven location type names |
| `page` | `page` / optional page on `paragraph` |
| `paragraph` | `paragraph` |
| `section` | `section.heading`, or optional `paragraph.section` (`location_type` disambiguates) |
| `anchor` | `anchor` / optional section anchor |
| `start` | `line_range.start` or `cell_range.start` |
| `end` | `line_range.end` or `cell_range.end` |
| `sheet` | optional `cell_range.sheet` |
| `slide` | `slide` |
| `revision` | citation `source_revision` when set |

Omit parameters that do not apply. Provider-native URLs (GitHub / Jira) may
keep their own fragment conventions; only Kernector-hosted paths are bound to
this table.

**Gap → [#701](https://github.com/mahmoudazaid/Kernector/issues/701) / #702.**

### D8. Legacy ingestion behavior

Sources ingested without offsets / locations remain valid citations with
`location=None`. Navigation should use `source_only` or `unavailable` with
reason `legacy_ingest` (or `not_resolvable`) when producers supply navigation —
never fabricate offsets. Legacy chunk rows decode as "no location" with no
error and nothing fabricated.

**Gap for backfill / extraction → #698 / #700.** Contract allows `location=None`
(tested in #334).

### D9. Revision consistency, processing profile, and ADR 0012 fingerprints

`source_revision` is an opaque non-blank string when set (commit / blob SHA,
provider updated token, or ADR 0012 content fingerprint). Consistency checks
between citation revision and catalog fingerprint are **not** implemented in
#334 (**Gap → #696 / #701**). Vocabulary + validation only in #334.

**Processing-profile impact** (locked here; implemented by #700):

- Location provenance is **additive chunk metadata**. #700 must track
  positions **without** changing chunk boundaries for the same input and
  settings (`application/chunking.py`). Therefore **do not** bump
  `ProcessingProfile.chunker_version` and **do not** change
  `processing_fingerprint` solely to land location provenance.
- Keeping location out of `ProcessingProfile` avoids the default
  `ReindexRequired` retrieval gate (ADR 0012 / #464): READY rows with a
  mismatched or NULL fingerprint would otherwise 409 every retrieval until
  every row — including uploads that sync never re-ingests — is rebuilt.
  Legacy NULL rows would also adopt a new profile under ADR 0012 rule 2
  without re-ingest, falsely looking location-aware.
- **Until #700 backfills or newly ingests with provenance**, citations stay
  valid with `location=None` (D8); retrieval continues under the existing
  profile.
- **Operator path for precision:** #700 owns optional backfill / re-ingest
  of sources that should gain locations (including re-upload for uploads when
  needed). That path must not require a workspace-wide profile bump or a
  409 window. ADR 0012 §8 full rebuild remains only for embedding-model /
  dimension changes, not for location metadata.
- Content / revision / metadata fingerprints are not redefined by this ADR.
  Metadata-only source updates leave existing chunk locations intact (#700).

### D10. Parent-resource fallback

Optional `ParentSourceReference` is provider-agnostic:

- `source_id: str`, `source_type: str` (mirrors `SourceReference` fields;
  **does not import** `application.contracts` — cycle prevention)
- optional `title`, `canonical_uri` (same optional-field rules as Citation)
- optional `workspace_id` for workspace scoping (ADR 0006); never trust
  caller-supplied workspace name as authority
- `authorization_result`: `allowed` | `denied` | `not_checked`
- `fallback_allowed: bool` — permission to use parent as navigation fallback
- `fallback_used: bool` — whether fallback **was actually used** for this
  citation’s navigation presentation

**Semantics:**

- `not_checked` **never** implies `allowed`.
- `fallback_used=True` requires `fallback_allowed=True`; otherwise reject.
- Parent authorization is **independent** of evidence / source authorization on
  the citation.
- Do not substitute parent identity for evidence identity.

**Production / enforcement Gaps:** parent population →
[#692](https://github.com/mahmoudazaid/Kernector/issues/692); runtime
enforcement → #697; no producer in #334.

### Boundary with #273

Citations = answer provenance. `AskRequest.grounding*` = request input.

Do **not** share or redefine grounding types as citation types.

Coordination: document in Related; no schema change for #273 in this Story.

### Citation field contract

Append six fields after `workspace_name`, all optional, default `None`, marked
**`KW_ONLY`** so existing positional construction of the first five fields is
unchanged:

| Field | Type | Default | Validation when not `None` |
| --- | --- | --- | --- |
| `title` | `str` | `None` | non-blank; max length **512** |
| `canonical_uri` | `str` | `None` | non-blank; max length **2048**; **no** URL parse / allowlist |
| `location` | closed location union | `None` | isinstance one of seven types; nested already validated |
| `source_revision` | `str` | `None` | non-blank; max length **256** |
| `parent_source` | `ParentSourceReference` | `None` | isinstance + nested validation |
| `navigation` | `CitationNavigation` | `None` | isinstance + D6 cross-field checks against citation URI |

Preserve `frozen=True`, `slots=True`, and existing `__post_init__` rules for
`reference`, `quote`, `chunk_index`, and workspace fields. Invalid nested
types → `ApplicationValidationError`.

`build_citations` preserves workspace stamping, hit ordering, duplicate
handling, and raised exceptions. It constructs `Citation` without setting the
six new fields (remain `None`).

### Location model

Exactly **seven** approved types. Frozen dataclasses with a shared
`location_type` discriminator. Unknown types / invalid values rejected at
construction (`DomainValidationError`); the application helper used by
`Citation` maps them to `ApplicationValidationError`. **No** PDF / Office /
HTML parser dependencies in application contracts.

**Shared scalar rules:**

- Integers: must be `int`; **reject `bool`**.
- Strings: reject non-`str`, empty, and whitespace-only; apply max lengths
  below.
- Unknown discriminator / wrong payload shape → reject.

| Type | Fields | Bounds / rules |
| --- | --- | --- |
| `page` | `page: int` | ≥ 1 |
| `paragraph` | `paragraph: int`; optional `page`; optional `section: str` | paragraph ≥ 1; page if set ≥ 1; section if set non-blank ≤ 256 |
| `cell_range` | optional `sheet`; `start: str`; `end: str` | sheet ≤ 64 if set; A1 pattern `^[A-Za-z]{1,3}[1-9][0-9]{0,6}$`; independent axes — `end_col >= start_col` **and** `end_row >= start_row` |
| `slide` | `slide: int` | ≥ 1 |
| `line_range` | `start: int`; `end: int` | start ≥ 1; end ≥ start; **inclusive** span `(end - start + 1) <= 500` |
| `section` | `heading: str`; optional `anchor` | heading non-blank ≤ 256; anchor if set uses `anchor` charset / length rules |
| `anchor` | `anchor: str` | non-blank ≤ 128; charset `[A-Za-z0-9._~-]` |

### Circular-import-safe package layout

Closed location types and `LocationProvenance` live in `domain/citations/` so
infrastructure and domain carriers can use them under layer gates:

```
domain/citations/
  __init__.py
  location.py          # seven closed EvidenceLocation types (DomainValidationError)
  ports.py             # LocationProvenance protocol (D3)
```

Replace grandfathered `application/citations.py` with package
`application/citations/`:

```
application/citations/
  __init__.py          # PEP 562 __getattr__ → build_citations; optional type re-exports
  location.py          # re-exports domain.citations.location; maps DomainValidationError
                       # → ApplicationValidationError on require_evidence_location
  navigation.py        # CitationNavigation; NO contracts import
  parent.py            # ParentSourceReference; NO contracts import
  build.py             # build_citations; imports Citation from application.contracts
  resolver.py          # CitationResolver port protocol only (D1)
```

**Import rules:**

- Infrastructure / domain code imports locations via
  `domain.citations.location` (never `application.citations.*`).
- `application/contracts.py` imports location / navigation / parent via
  **submodule paths** (`from application.citations.location import ...`), never
  via package `__init__` for types that would eager-load `build`.
- `parent.py` stores mirrored `source_id` / `source_type` and **does not import**
  `contracts`.
- `__init__.py` must **not** eagerly import `build.py`. Use PEP 562
  `__getattr__` to lazy-load `build_citations`.
- Preserve `from application.citations import build_citations` for all existing
  callers.

Architecture tests: remove `citations` from the grandfathered root allowlist
once the root `.py` is gone — **no new grandfathered exceptions**. Forbid
**direct** imports of `infrastructure`, `presentation`, `composition`,
`packs`, provider SDKs, and LLM frameworks from `application/citations/**`,
and pin the **transitive** import closure via a subprocess `sys.modules`
check in `test/architecture/test_citation_boundaries.py`.

## Consequences

**Positive**

- One locked citation navigation contract for Feature #695 Stories.
- Additive KW_ONLY fields preserve existing callers and wire projections.
- Closed location / navigation / parent validation fails closed without
  inventing format or auth behavior.
- Package migration shrinks ADR 0008 grandfathering and keeps imports acyclic.

**Negative / deferred**

- Resolvers, URL trust, extraction, previews, and Chat / MCP projections remain
  Gaps (#696–#704).
- Parent identity uses mirrored fields rather than embedding `SourceReference`
  (cycle-safe); changing that requires an ADR amendment.

**Enforcement in #334**

- Contract / location / navigation / parent / import-smoke / architecture tests
  under `test/application/` and `test/architecture/`.
- Gaps without #334 tests are listed below with owning tickets.

## Gaps

| Gap | Owner |
| --- | --- |
| Concrete `CitationResolver` | #696 |
| `CitationUrlPolicy` implementation, host checks, runtime auth / redaction | #697 |
| `LocationProvenance` producer modules + contract suite (port/types home: `domain/citations/`) | #698 |
| Format / connector provenance producers (incl. TXT ATX rule) | #699 |
| Chunk derivation / persistence of location provenance; optional backfill without `chunker_version` / `processing_fingerprint` bump | #700 |
| Preview route using D7 query parameters | #701 |
| Public base URL setting + absolute hosted links | #702 |
| Chat / MCP / OpenAPI citation projections | #703 / #704 |
| Parent population in production | #692 |
| Grounding request types (boundary only here) | #273 |
| Related citation UX / context (no wire change here) | #283 |

## Related docs

- Feature [#695](https://github.com/mahmoudazaid/Kernector/issues/695)
- Story [#334](https://github.com/mahmoudazaid/Kernector/issues/334)
- Dependents [#696](https://github.com/mahmoudazaid/Kernector/issues/696)–[#704](https://github.com/mahmoudazaid/Kernector/issues/704)
- Coordinates [#273](https://github.com/mahmoudazaid/Kernector/issues/273),
  [#283](https://github.com/mahmoudazaid/Kernector/issues/283),
  [#692](https://github.com/mahmoudazaid/Kernector/issues/692)
- [ARCHITECTURE.md](../../ARCHITECTURE.md)
- ADRs 0001, 0005, 0006, 0008, 0010–0017
