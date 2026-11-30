# ADR 0016: Permission catalog and scoped RBAC

## Status

Accepted

## Context

[#456](https://github.com/mahmoudazaid/Kernector/issues/456) requires one
server-side authorization model for system-, workspace-, and project-scoped
actions. Authentication and principals are [#182](https://github.com/mahmoudazaid/Kernector/issues/182);
membership and project grants are [#446](https://github.com/mahmoudazaid/Kernector/issues/446);
trusted caller resolution is [ADR 0014](0014-trusted-workspace-context.md) /
[#447](https://github.com/mahmoudazaid/Kernector/issues/447).

`ProjectAccessPolicy.can_read` remains a project-isolation gate only. Action
authorization must not scatter `is_admin` checks across HTTP/MCP adapters.

## Decision

1. **Explicit catalog** — Eight permission keys:
   `system.users.manage`, `system.workspaces.manage`, `system.settings.manage`,
   `workspace.memberships.manage`, `workspace.projects.manage`,
   `workspace.ai_settings.manage`, `project.read`, `project.write`.
   `system_admin` lists all eight explicitly (not a wildcard). New catalog
   keys do not attach to any role until listed in that role’s grant tuple.

2. **Role matrix** — `system_admin` (all eight); `workspace_admin` (workspace.*
   + project read/write); `member` (project read/write); `viewer` (project
   read). Evaluation is default-deny via `AuthorizationPolicy.allows`.

3. **Assignments** — `RoleAssignments` carries enabled system roles plus
   **active** membership roles keyed by `workspace_id`. Trusted `AuthScope`
   comes from server resolution only; client scope/role/permission claims are
   ignored. Inactive memberships contribute nothing.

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
   HTTP → #457; `system.settings.manage` → #36; `workspace.ai_settings.manage`
   → #465; broader multi-workspace audit → #450.

## Consequences

- HTTP/MCP consume the shared policy; endpoint-local role forks for covered
  actions are absent.
- Operators bootstrap System Admin via CLI; #446 membership CLI still defaults
  to `member`.
- Does not claim Admin UI, multi-instance readiness, or MCP tool allowlists
  (#324).

## Related docs

- [ADR 0013](0013-local-user-auth-and-preferences.md)
- [ADR 0014](0014-trusted-workspace-context.md)
- [#456](https://github.com/mahmoudazaid/Kernector/issues/456)
- [#446](https://github.com/mahmoudazaid/Kernector/issues/446)
- [#447](https://github.com/mahmoudazaid/Kernector/issues/447)
