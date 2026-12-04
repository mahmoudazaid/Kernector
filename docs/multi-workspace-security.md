# Multi-workspace security claim (#450)

## Supported

**Single-instance multi-workspace** is supported: one Kernector app process may
host multiple workspaces with membership isolation, trusted workspace context,
workspace-scoped catalog/vector/lexical stores, connector grants, chat and
project-aware paths, and MCP profiles. Cross-workspace reads, mutations,
callbacks, disconnects, and purges are denied with sanitized HTTP/MCP outcomes.
**Ask / retrieve** may fan out automatically across workspaces where the caller
has an active membership and at least one readable project (#497); clients do
not choose a retrieval scope or send workspace-ID lists. Evidence and citations
stamp `workspace_id` per hit. Empty evidence uses a generic insufficient-
knowledge message (no existence leakage for other workspaces). Mutations remain
bound to the active workspace. Security-relevant outcomes append closed-field
audit events (`auth_audit_events`, `GET /api/v1/workspace/audit/events` with
`system.audit.read`) that never store tokens, provider payloads, or retrieved
content. RBAC direct-grant mutations continue to use the separate
`auth_rbac_audit` table (#538 / #563). Workspace membership permissions come
from the workspace’s active permission scheme plus direct grants; custom roles
were removed and expanded to grants by #563.

## Not claimed

**Multi-instance / multi-replica** readiness is **not** claimed. Shared
persistence across replicas remains
[#271](https://github.com/mahmoudazaid/Kernector/issues/271) +
[#270](https://github.com/mahmoudazaid/Kernector/issues/270).

Membership grant/revoke/disable audit emission waits on the authenticated
membership admin HTTP surface
([#457](https://github.com/mahmoudazaid/Kernector/issues/457)).

## Related

- [ADR 0006](adr/0006-workspace-scope-identity.md)
- [ADR 0014](adr/0014-trusted-workspace-context.md)
- [ADR 0015](adr/0015-workspace-scoped-vector-lexical.md)
- [ADR 0016](adr/0016-permission-catalog-and-rbac.md)
- [#450](https://github.com/mahmoudazaid/Kernector/issues/450)
- [#497](https://github.com/mahmoudazaid/Kernector/issues/497)
