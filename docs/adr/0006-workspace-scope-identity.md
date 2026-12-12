# ADR 0006: Workspace scope identity

## Status

Accepted — rewritten for [#591](https://github.com/mahmoudazaid/Kernector/issues/591) /
[#592](https://github.com/mahmoudazaid/Kernector/issues/592).

**Numbering:** Decisions **1–8** keep their historical numbers so citations in
[ADR 0007](0007-retire-json-document-catalog.md) (Decisions 2, 3, 6, 8) and
[ADR 0014](0014-trusted-workspace-context.md) (Decision 2) remain valid.
Decision **1**’s single-string identity is superseded by Decision **9**.
Decisions **4**, **5**, and **7** remain in force with the internal scope key
renamed to `workspace_uuid` after cutover. Decisions **2**, **3**, **6**, and
**8** remain superseded for the live runtime by ADR 0007 as previously
recorded. Decisions **9+** are the #591/#592 identity-model amendments.

## Context

[#131](https://github.com/mahmoudazaid/Kernector/issues/131) required an
approved project/workspace/authorization model before SQL catalog work.
That work is owned by
[EPIC #257](https://github.com/mahmoudazaid/Kernector/issues/257)
(Project Workspaces and Authorization). The first child was
[#258](https://github.com/mahmoudazaid/Kernector/issues/258).

This ADR originally recorded the **resolved scope identity** and the **minimal
authorization rule** #131 must persist when SQL is selected. Accepting it
unblocked only #131’s scoped SQL catalog design and implementation. It did
**not** make Kernector multi-tenant-safe.

[#182](https://github.com/mahmoudazaid/Kernector/issues/182) is sign-in and
personalisation only. It explicitly excludes full organisation RBAC and is
**not** delivery of the workspace authorization model.

> **Historical context (superseded by ADR 0007):** Composition formerly wired
> `JsonDocumentCatalog` directly. `DOCUMENT_CATALOG_PATH` selected only that
> JSON file path; it did not choose among adapters. This ADR did not introduce
> SQL adapter selection or a catalog backend switch.

[#591](https://github.com/mahmoudazaid/Kernector/issues/591) /
[#592](https://github.com/mahmoudazaid/Kernector/issues/592) replace the
legacy single string `workspace_id` identity with a triad:
`workspace_uuid` (internal scope key), `workspace_slug` (URL/display handle),
and `name` (human label). Legacy validators and the provisional allowlist
remain until [#598](https://github.com/mahmoudazaid/Kernector/issues/598)
completes the cutover. Product URL routing under `/w/{workspace_slug}` is
tracked by [#709](https://github.com/mahmoudazaid/Kernector/issues/709).

## Decision

1. **~~Scope identity is `workspace_id`~~** — **Superseded by Decision 9** for
   the #591/#592 identity model. Historical text: a case-sensitive identifier
   that `fullmatch`es `[A-Za-z0-9_-]+` and is at most 64 characters. Until the
   Decision 10 cutover, production code may still bind that legacy string via
   provisional allowlisted call sites.

2. **~~Server-side configuration only~~** — **Superseded by
   [ADR 0007](0007-retire-json-document-catalog.md).** Resolve `workspace_id`
   only from trusted server-side configuration
   (`DOCUMENT_CATALOG_WORKSPACE_ID`). Never accept it from HTTP requests or any
   user-controlled input. Historical text required validation at
   `load_settings()` whenever the value was present (including under JSON) and
   required it only when SQL was selected. Live runtime: strip/store at load;
   require and validate charset/length when building the SQL catalog.
   **Further narrowed by [ADR 0014](0014-trusted-workspace-context.md):** env
   is no longer the sole product-request workspace source (trusted selection
   from principal + membership); env remains bootstrap/catalog binding only
   until #448.

3. **~~No reserved default~~** — **Superseded by
   [ADR 0007](0007-retire-json-document-catalog.md).** There is no reserved
   `"default"` workspace and no implicit fallback. Historical text: JSON did
   not require `DOCUMENT_CATALOG_WORKSPACE_ID`; selecting SQL or running
   JSON→SQL migration did. Live runtime: SQL is the only catalog; workspace is
   required at catalog build.

4. **SQL uniqueness (carried forward)** — uniqueness is
   `(workspace_uuid, source_type, source_id)` after the Decision 10 cutover
   (and `(workspace_id, source_type, source_id)` until then). Never global
   `(source_type, source_id)`. The internal scope key is always bound as a
   query parameter and never interpolated into SQL or DDL — table, schema, or
   index names. The scope-key column uses a case-sensitive (binary or
   deterministic) collation, so the uniqueness constraint preserves
   case-sensitivity of the stored value.

5. **Port stays unscoped (carried forward)** — `DocumentCatalog` stays
   unscoped. Composition binds each `SqlDocumentCatalog` instance to **exactly
   one** internal scope key (`workspace_uuid` after cutover; legacy
   `workspace_id` until then) at construction; `get` / `all` / `upsert` /
   `delete` see only that workspace.

6. **~~JSON adapter is unscoped~~** — **Superseded by
   [ADR 0007](0007-retire-json-document-catalog.md).**
   `JsonDocumentCatalog` is retired; it is no longer a live adapter.

7. **Minimal authorization rule (SQL) (carried forward)** — the current trusted
   single-user deployment is authorized only for its configured workspace. A
   bound `SqlDocumentCatalog` must not read, update, list, or delete another
   workspace’s rows. After cutover, “configured workspace” means the trusted
   `workspace_uuid` from ADR 0014 context, not a client-supplied slug or UUID.

8. **~~JSON→SQL importer~~** — **Superseded by
   [ADR 0007](0007-retire-json-document-catalog.md).** The migrator and migrate
   CLI are removed. Operators with remaining JSON rows must migrate on a prior
   release before upgrading.

9. **Identity triad** — every workspace has:
   - **`workspace_uuid`** — RFC 9562 UUID version 4, stored and compared as
     lowercase hex with hyphens. Minted only by trusted server code
     (`new_workspace_uuid`). This is the **internal scope key** for storage,
     composition binding, RBAC, and audit after cutover.
   - **`workspace_slug`** — URL/display handle. **Strict** form (new writes):
     lowercase `[a-z0-9]+(?:-[a-z0-9]+)*`, length 1–64. **Legacy accept**
     (read/migrate only): case-sensitive `[A-Za-z0-9_-]+`, length 1–64, matching
     Decision 1’s historical shape. Resolve lookups remain byte-exact /
     case-sensitive; new auto-generated slugs must still avoid ASCII
     case-fold collisions with occupied legacy slugs
     (`workspace_slug_conflicts_with_occupied`).
   - **`name`** — human label, trimmed, 1–128 characters after trim, rejecting
     ASCII C0/C1 controls and Unicode line/paragraph separators
     (U+2028 / U+2029).

10. **Atomic cutover** — no dual-write / dual-read window across releases.
    The [#591](https://github.com/mahmoudazaid/Kernector/issues/591) Feature
    remaps persistence and composition bindings across S2–S7 in one coordinated
    cutover: [#593](https://github.com/mahmoudazaid/Kernector/issues/593)
    (auth registry), [#594](https://github.com/mahmoudazaid/Kernector/issues/594)
    (catalog / workspace store / feedback),
    [#595](https://github.com/mahmoudazaid/Kernector/issues/595)
    (connectors / vault AAD / OAuth / Chroma),
    [#596](https://github.com/mahmoudazaid/Kernector/issues/596)
    (trusted context / MCP / composition / cache keys).
    [#598](https://github.com/mahmoudazaid/Kernector/issues/598) owns the
    zero-legacy guards and cutover-complete startup gate (emptying the
    provisional allowlist), not the remaps themselves. Until cutover, a
    **shrink-only** provisional allowlist
    (`PROVISIONAL_LEGACY_WORKSPACE_ID_ALLOWLIST`, architecture tests) tracks
    modules that still import legacy `workspace_id` validators. New production
    modules must not adopt those APIs.

11. **Slugify and uniqueness helpers** — `slugify_workspace_name` follows
    NFKC → casefold → strip combining marks → drop remaining non-ASCII →
    non-`[a-z0-9]` runs to `-` → trim → empty → `workspace` → truncate to ≤64
    without edge hyphens (then strict validate). Examples: `"Café"` → `cafe`,
    `"Ørsted Data"` → `rsted-data`. `generate_unique_workspace_slug` either
    validates an **explicit** slug (format + reserved + occupied; never
    silently rewritten) or auto-generates from *name* with `-2`, `-3`, …
    suffixes. Exhaustion raises `WorkspaceSlugGenerationExhausted`. Domain
    raise messages for reserved / conflict failures name the field only —
    they must not embed the rejected value (safe for logs / client surfaces).

12. **Reserved slugs under `/w/`** — `RESERVED_WORKSPACE_SLUGS_UNDER_W` is the
    authoritative reserved set for static segments under `/w/`. It starts empty
    until a real static route exists. `is_reserved_workspace_slug` and
    generation/create paths consult that set. Align any product routing story
    ([#709](https://github.com/mahmoudazaid/Kernector/issues/709)) with this
    constant name.

13. **Product URL namespace** — Hub product URLs use `/w/{workspace_slug}/…`
    after [#709](https://github.com/mahmoudazaid/Kernector/issues/709). Slug →
    UUID edge resolve is a presentation/composition concern with trusted
    workspace context (ADR 0014); this ADR only pins the identity types and
    reserved-slug policy. Implementation of routing is out of #592 scope.

14. **Create response and UUID exposure** — successful Create Workspace
    responses (when Create is wired to the triad) return
    `{workspace_uuid, workspace_slug, name}`. Public product requests address
    workspaces by `workspace_slug` (resolved to `workspace_uuid` at the edge
    per Decision 13 / ADR 0014). A `workspace_uuid` in any client request is
    ignored or rejected — never used as the trusted scope key. Clients may
    retain `workspace_uuid` from trusted server responses only as an opaque
    correlation / display value, not as an addressing scheme. List, select,
    grants, citations, and MCP keys either carry `workspace_uuid` as an
    opaque, read-only field next to `workspace_slug` / `name`, or carry slug +
    name only. Request-time Create HTTP wiring remains deferred to a later
    story under #591; this decision locks the contract only.

15. **Deferred DB uniqueness** — durable unique indexes on
    `(workspace_uuid)` and `(workspace_slug)` (and any case-fold index policy)
    are owned by the auth registry remap
    ([#593](https://github.com/mahmoudazaid/Kernector/issues/593)), not by
    domain value objects. Conflict / 409 semantics for occupied slugs at Create
    are owned by [#597](https://github.com/mahmoudazaid/Kernector/issues/597).

## Consequences

- Accepting the original ADR unblocked only
  [#131](https://github.com/mahmoudazaid/Kernector/issues/131)’s scoped SQL
  catalog.
- [#257](https://github.com/mahmoudazaid/Kernector/issues/257) / [#450](https://github.com/mahmoudazaid/Kernector/issues/450)
  deliver membership, trusted context, retrieval isolation, connector grants,
  cross-workspace leakage tests, and safe audit events for **single-instance
  multi-workspace** readiness — see
  [multi-workspace-security.md](../multi-workspace-security.md).
  Multi-instance / multi-replica shared persistence remains
  [#271](https://github.com/mahmoudazaid/Kernector/issues/271) +
  [#270](https://github.com/mahmoudazaid/Kernector/issues/270).
- `DOCUMENT_CATALOG_WORKSPACE_ID` is not part of the current JSON runtime.
  `load_settings()` must not require it while JSON is the wired catalog, but
  validates it whenever it is present. It becomes required only when SQL is
  selected or JSON→SQL migration runs — work that remains in #131.
  **Superseded for the live runtime by [ADR 0007](0007-retire-json-document-catalog.md):**
  JSON is retired; workspace is required when building the SQL catalog, not for
  every settings load.
- Domain types live in `domain/auth/workspace_identity.py`. Architecture tests
  under `test/architecture/test_legacy_workspace_id_allowlist.py` enforce the
  shrink-only legacy allowlist (including Import / `ImportFrom` package forms)
  until #598.
- ADR 0007 and ADR 0014 citations of Decisions 2, 3, 6, 8 and Decision 2
  respectively remain correct under this numbering.

## Related docs

- [ADR 0001](0001-domain-agnostic-knowledge-foundation.md) — catalog port
  (historical JSON wiring superseded by ADR 0007)
- [ADR 0007](0007-retire-json-document-catalog.md) — retires JSON catalog and
  updates workspace load rules
- [ADR 0014](0014-trusted-workspace-context.md) — trusted workspace selection
- [ARCHITECTURE.md](../../ARCHITECTURE.md) — catalog adapter selection
- [EPIC #257](https://github.com/mahmoudazaid/Kernector/issues/257) — Project
  Workspaces and Authorization
- [#258](https://github.com/mahmoudazaid/Kernector/issues/258) — original
  implementing story
- [#131](https://github.com/mahmoudazaid/Kernector/issues/131) — scoped SQL
  catalog, unblocked by this ADR
- [#182](https://github.com/mahmoudazaid/Kernector/issues/182) — sign-in and
  personalisation; not this model
- [multi-workspace-security.md](../multi-workspace-security.md) — single-instance
  claim vs multi-instance deferral (#450)
- [#450](https://github.com/mahmoudazaid/Kernector/issues/450) — leakage suite
  and safe audit events
- [#591](https://github.com/mahmoudazaid/Kernector/issues/591) — Workspace
  Identity and Tenancy epic
- [#592](https://github.com/mahmoudazaid/Kernector/issues/592) — domain identity
  types (this rewrite’s implementing story)
- [#593](https://github.com/mahmoudazaid/Kernector/issues/593) — auth registry
  remap + durable UNIQUE indexes
- [#594](https://github.com/mahmoudazaid/Kernector/issues/594) /
  [#595](https://github.com/mahmoudazaid/Kernector/issues/595) /
  [#596](https://github.com/mahmoudazaid/Kernector/issues/596) — remaining
  persistence / composition remaps
- [#597](https://github.com/mahmoudazaid/Kernector/issues/597) — Create API /
  409 conflict semantics
- [#598](https://github.com/mahmoudazaid/Kernector/issues/598) — zero-legacy
  guards and cutover-complete startup gate
- [#709](https://github.com/mahmoudazaid/Kernector/issues/709) — `/w/` product
  URL routing
