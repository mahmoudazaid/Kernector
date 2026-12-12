# ADR 0006: Workspace scope identity

## Status

Accepted (rewritten for [#591](https://github.com/mahmoudazaid/Kernector/issues/591) /
[#592](https://github.com/mahmoudazaid/Kernector/issues/592); clarifying
supersession of the prior single-string `workspace_id` identity model)

## Context

Workspace scope must isolate catalogs, vector/lexical indexes, connector
credentials, and product authorization. The prior decision treated a single
case-sensitive `workspace_id` string (`[A-Za-z0-9_-]+`, ≤64) as both the
operator-facing label and the internal scope key, with
`DOCUMENT_CATALOG_WORKSPACE_ID` as a process bootstrap source (later
superseded for product HTTP selection by
[ADR 0014](0014-trusted-workspace-context.md)).

[#591](https://github.com/mahmoudazaid/Kernector/issues/591) requires an
atomic cutover to a UUID + slug + display-name triad, mandatory
`/w/{workspace_slug}/…` product URL namespace, and removal of dual-write /
mixed-mode / fallback identity. Domain types and helpers land in
[#592](https://github.com/mahmoudazaid/Kernector/issues/592); persistence,
edge resolve, Create contract, and zero-legacy cleanup are follow-on
children under #591.

## Decision

1. **Identity triad** — Every workspace has:
   - `workspace_uuid` — RFC 9562 UUIDv4, canonical lowercase hyphenated
     string. Backend-only mint (`new_workspace_uuid`). Immutable. Never
     client-authoritative; parse/accept is not mint.
   - `workspace_slug` — public path segment and operator-facing stable
     label. New slugs: `[a-z0-9]+(?:-[a-z0-9]+)*`, ≤64.
   - `name` — display name (1–128 Unicode, no control/newline). Names may
     duplicate; slugs are globally unique (enforcement in persistence /
     Create stories).

2. **Atomic cutover** — No dual-write, no mixed UUID/slug internal keys,
   no “accept either” internal fallback. Cutover stories remap stores and
   edges so internal scope keys become UUID-only after edge resolve.

3. **Legacy `workspace_id` → `workspace_slug`** — Existing ids migrate
   byte-for-byte into `workspace_slug` via `accept_legacy_workspace_slug`
   (`[A-Za-z0-9_-]+`, ≤64). Do not silent-rewrite case or `_`. Document
   collisions/conflicts; never invent a new slug for a conflicting legacy
   row without an explicit migration decision. Post-cutover create-time
   helpers may case-fold ASCII when checking occupied sets
   (`workspace_slug_conflicts_with_occupied`); binary resolve remains
   case-sensitive for stored legacy rows.

4. **Slugify / unique helpers** — `slugify_workspace_name` uses NFKC,
   ASCII fold, punctuation→hyphens, truncate to ≤64, empty→`workspace`.
   `generate_unique_workspace_slug` auto path appends `-2`, `-3`, …
   (truncate base to keep full slug ≤64). Explicit slug validates format
   only and is never mutated at this layer; persistence/Create owns 409
   on conflict. Domain authority is NFKC; frontend NFKD slug helpers
   align in Create/routing stories, not in #592.

5. **Reserved under `/w/`** — Centralized empty policy today
   (`RESERVED_WORKSPACE_SLUGS_UNDER_W = frozenset()`). Add a token only
   when a real static route exists under `/w/`. No speculative reserved
   list.

6. **URL architecture** — Product workspace surfaces use mandatory
   `/w/{workspace_slug}/…`, separating system routes (`/admin`,
   `/settings`) from workspace routes (`/w/{slug}/admin`,
   `/w/{slug}/chat`, …). Resolve slug→`workspace_uuid` once at the edge
   before membership/authorization; URL slug is never access proof.
   Until the workspace-scoped routing story lands, selection remains
   principal + membership + session per ADR 0014 Decision 1.

7. **Create contract (target)** — Public Create accepts `{name, slug?}`;
   server mints UUID and derives or validates slug. Interim
   [#583](https://github.com/mahmoudazaid/Kernector/issues/583) /
   `workspace_validation.validate_new_workspace` remains until
   [#597](https://github.com/mahmoudazaid/Kernector/issues/597).

8. **Deferred uniqueness / persistence** — Live uniqueness UI, DB
   `UNIQUE` on slug, atomic insert, 409 on explicit conflict,
   archived-slug reservation, and advisory UI checks are owned by
   [#593](https://github.com/mahmoudazaid/Kernector/issues/593) /
   [#597](https://github.com/mahmoudazaid/Kernector/issues/597) as
   appropriate. Domain helpers only take a supplied occupied-slug set.

9. **Provisional legacy allowlist** — Until
   [#598](https://github.com/mahmoudazaid/Kernector/issues/598),
   architecture tests keep a shrink-only inventory of modules that still
   treat string `workspace_id` via legacy validators
   (`infrastructure.catalog.workspace`,
   `domain.auth.workspace_validation` identity APIs). New hits fail
   closed; #598 empties the allowlist.

## Consequences

- Internal ports, stores, and authorization callers move to
  `workspace_uuid` after edge resolve (#593–#596).
- Operators and Hub URLs address workspaces by slug under `/w/…`
  (routing story under #591).
- Legacy catalog/env validators remain until remaps and Create cutover;
  they must not grow to new modules.
- [ADR 0014](0014-trusted-workspace-context.md) keeps trusted selection
  until routing cutover, then requires slug→UUID resolve before authz.

## Related docs

- [ADR 0014](0014-trusted-workspace-context.md)
- [ADR 0013](0013-local-user-auth-and-preferences.md)
- [ADR 0008](0008-group-modules-by-concern.md)
- [ADR 0017](0017-architecture-governance-and-extension-standards.md)
- `domain/auth/workspace_identity.py`
- [#591](https://github.com/mahmoudazaid/Kernector/issues/591)
- [#592](https://github.com/mahmoudazaid/Kernector/issues/592)
