# ADR 0016: Permission catalog and scoped RBAC

## Status

Accepted (amended by [#509](https://github.com/mahmoudazaid/Kernector/issues/509))

## Context

[#456](https://github.com/mahmoudazaid/Kernector/issues/456) requires one
server-side authorization model for system-, workspace-, and project-scoped
actions. Authentication and principals are [#182](https://github.com/mahmoudazaid/Kernector/issues/182);
membership and project grants are [#446](https://github.com/mahmoudazaid/Kernector/issues/446);
trusted caller resolution is [ADR 0014](0014-trusted-workspace-context.md) /
[#447](https://github.com/mahmoudazaid/Kernector/issues/447).
[#509](https://github.com/mahmoudazaid/Kernector/issues/509) requires active
`system_admin` to receive every registered catalog permission automatically.

`ProjectAccessPolicy.can_read` remains a project-isolation gate only. Action
authorization must not scatter `is_admin` checks across HTTP/MCP adapters.

## Decision

1. **Explicit catalog** — Registered permission keys live in
   `PERMISSION_CATALOG` (currently eleven:
   `system.users.manage`, `system.workspaces.manage`,
   `system.workspaces.create`, `system.settings.manage`, `system.audit.read`,
   `workspace.memberships.manage`, `workspace.projects.manage`,
   `workspace.ai_settings.manage`, `workspace.connectors.manage`,
   `project.read`, `project.write`). Unknown keys remain default-deny.
   **System Admin grants are catalog-derived:** `ROLE_PERMISSIONS["system_admin"]`
   (and any `SYSTEM_ADMIN_PERMISSIONS` alias) **is** `PERMISSION_CATALOG`.
   Newly registered catalog keys attach to active `system_admin` without a
   separate role-list edit. Other roles and schemes do **not** auto-inherit
   new catalog keys; they keep explicit grant tuples / bindings.
   `system.audit.read` is fixed-role-granted to `system_admin` via the catalog
   derive; system-scoped direct grants may also confer it (see §10).

2. **Role matrix** — Fixed matrix `ROLE_PERMISSIONS` holds **only**
   `system_admin` (catalog-derived). Workspace membership roles
   (`workspace_admin` / `member` / `viewer`) receive workspace and project
   permissions from the workspace’s **active permission scheme** bindings
   (seeded default scheme mirrors the former matrix literals), plus retained
   direct grants. Evaluation is default-deny via `AuthorizationPolicy.allows`.
   A membership with no active-scheme row contributes no scheme permissions.

3. **Assignments** — `RoleAssignments` carries enabled system roles, **active**
   membership roles keyed by `workspace_id`, and `workspace_schemes` (scheme
   per active membership workspace). Trusted `AuthScope` comes from server
   resolution only; client scope/role/permission claims are ignored. Inactive
   memberships contribute nothing.

4. **`auth_system_roles`** — Table keyed by `user_id` with `status`
   `active|disabled`. Enabled admin count (active role + active user) runs
   inside the same SQLite write transaction as revoke, demotion, disable, and
   delete. Disabled admin rows do not satisfy the last-admin guard. Bootstrap
   CLI grants the first admin when enabled count is zero and rejects disabled
   targets; further grants require an enabled System Admin actor
   (`presentation.cli.grant_system_admin` / `revoke_system_admin`).

5. **Membership mutations** — Role change, disable, revoke, and regrant use
   `workspace.memberships.manage` on the trusted workspace. Grantable targets:
   system_admin → `workspace_admin|member|viewer`; workspace_admin →
   `member|viewer`; member/viewer → none. Cannot assign `system_admin` via
   membership APIs. Operator CLI `grant_workspace_access --role` offers only
   `workspace_admin` and `member` until product HTTP write routes (beyond
   projects) enforce `project.write` for `viewer`.

6. **Project dual-check** — Covered project actions require both
   `ProjectAccessPolicy.can_read` and `project.read` / `project.write` with an
   explicit project scope. List endpoints apply both checks per item. Create
   project requires `workspace.projects.manage`. Deny before side effects;
   foreign/unauthorized projects stay sanitized 404; workspace/system denial
   without probing is 403; missing auth is 401.

7. **Deferred entry points** — Permissions without product routes yet:
   `system.users.manage` → #454; `system.workspaces.manage` / membership admin
   HTTP → #457; `workspace.ai_settings.manage` → workspace-scoped AI profiles
   (not System AI Settings). **Delivered by [#450](https://github.com/mahmoudazaid/Kernector/issues/450):**
   general append-only `AuditEvent` / `auth_audit_events` (orthogonal to #538
   `auth_rbac_audit`), `GET /api/v1/workspace/audit/events` gated by
   `system.audit.read`, and the single-instance multi-workspace leakage suite.
   Membership grant/revoke/disable audit emitters remain deferred to #457.

8. **`system.settings.manage` (delivered by [#36](https://github.com/mahmoudazaid/Kernector/issues/36))** —
   Every `/api/v1/system/ai/*` route (admin reads and mutations) requires this
   permission at `AuthScope.system()`. Covered mutations include provider
   connection create/update, credential **rotate**, provider **disable/enable**,
   model allowlist add/toggle/remove, catalog refresh, and
   chat/embedding defaults. **Disable is reversible and is not revocation**;
   an explicit credential revoke HTTP operation is deferred—do not equate
   disable with revoke. UI hiding of Admin Settings is UX only; FastAPI is
   authoritative.

9. **System AI vs personal preferences** — Personal provider/model preferences
   (`GET`/`PUT /api/v1/me/preferences`, ADR 0013) must **not** require
   `system.settings.manage`. When any System AI provider configuration exists,
   the registry is authoritative: eligibility uses
   `list_eligible_default_models(..., purpose="chat")` (including Ollama) and
   fails closed (422 invalid pair; 503 when eligibility data is unavailable).
   Generation knobs (temperature / max_tokens / top_p) remain client-local and
   are never System Admin operations.

10. **Permission schemes and direct grants ([#563](https://github.com/mahmoudazaid/Kernector/issues/563);
    supersedes #538 custom roles)** —
    Jira-style **permission schemes** replace named custom roles. v1 ships one
    seeded built-in default scheme (`scheme_default_v1`) whose bindings equal
    the former workspace/project `ROLE_PERMISSIONS` literals for
    `workspace_admin` / `member` / `viewer`. Every workspace id known to auth
    has exactly one row in `auth_workspace_active_schemes`; scheme HTTP is
    **read-only** (list/detail + workspace active scheme). Scheme CRUD,
    binding edits, and multi-scheme assign are deferred.
    Per-principal **direct grants** remain additive without changing the #456
    catalog, resource-scope rules, or #446 project isolation. Grant storage
    scope is only `system | workspace` (with `workspace_id` when workspace).
    Resource `AuthScope` remains `system | workspace | project`.
    Workspace-scoped grants may contain only `workspace.*` and `project.*`;
    system-scoped grants may contain any registered catalog key.
    System-scoped `workspace.*` / `project.*` never succeed at
    `AuthScope.system()`, but **do** apply in every workspace (unchanged
    `_holding_applies_to_resource` reach — system-scoped custom roles that
    held those permissions were expanded to equivalent system grants).
    Provenance types: `fixed_role` (system_admin matrix only),
    `permission_scheme`, `direct_grant`. Evaluation stays on
    `AuthorizationPolicy.allows` / the canonical provenance evaluator.
    Grant mutations require `system.users.manage` (system target) or
    `workspace.memberships.manage` (trusted workspace target), with
    delegation dominance (scheme-derived for workspace roles), active
    user/membership prerequisites, and self-escalation only when adding
    capability. Audit rows append only on successful grant/revoke inside a
    `BEGIN IMMEDIATE` RBAC unit of work (`auth_rbac_audit`).
    Forward migration 008 expanded every custom-role assignment to
    idempotent direct grants (membership roles unchanged; no closest-role
    remap) then dropped custom-role tables.
    `GET /api/v1/auth/me` (and login `MeResponse`) expose **effective
    system-scope permissions** from fixed roles and direct grants.
    Typed provenance for debugging/admin UIs remains on
    `/api/v1/system/rbac/...` and `/api/v1/workspace/rbac/...`.
    Grants never affect `count_enabled_system_admins` or last-admin
    bootstrap. No project-scoped RBAC grant rows and no new Project entity.

## Consequences

- HTTP/MCP consume the shared policy; endpoint-local role forks for covered
  actions are absent.
- Operators bootstrap System Admin via CLI; #446 membership CLI still defaults
  to `member`. Hub **Users** `/users` (#454) manages local users and
  system-scoped direct grants for principals with `system.users.manage`.
- Does not claim multi-instance readiness or MCP tool allowlists (#324).
  Single-instance multi-workspace readiness is claimed by #450 —
  see [multi-workspace-security.md](../multi-workspace-security.md).
- System AI Settings RBAC and personal-preference allowlist boundaries are
  enforced server-side (#36); #465/#527 own storage and Admin Settings UX.
- #454/#457 consume membership UI and grant surfaces; scheme write APIs and
  friendly role labels remain out of #563.

## Related docs

- [ADR 0013](0013-local-user-auth-and-preferences.md)
- [ADR 0014](0014-trusted-workspace-context.md)
- [multi-workspace-security.md](../multi-workspace-security.md)
- [#456](https://github.com/mahmoudazaid/Kernector/issues/456)
- [#446](https://github.com/mahmoudazaid/Kernector/issues/446)
- [#447](https://github.com/mahmoudazaid/Kernector/issues/447)
- [#450](https://github.com/mahmoudazaid/Kernector/issues/450)
- [#509](https://github.com/mahmoudazaid/Kernector/issues/509)
- [#36](https://github.com/mahmoudazaid/Kernector/issues/36)
- [#465](https://github.com/mahmoudazaid/Kernector/issues/465)
- [#538](https://github.com/mahmoudazaid/Kernector/issues/538)
- [#563](https://github.com/mahmoudazaid/Kernector/issues/563)
