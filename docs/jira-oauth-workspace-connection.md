# Jira Cloud OAuth: per-workspace grant and state (catalog SQLite)

## Ownership model

Kernector stores a **workspace-owned** Jira Cloud OAuth grant. The trusted
server-side `workspace_id` from
[#447](https://github.com/mahmoudazaid/Kernector/issues/447) is the only grant
authorization key. Client-supplied workspace identifiers are never
authorization input.

Each grant row is identified by `(workspace_id, connector_id)`. This release
keeps **one grant per workspace**. Site selection, project keys, sync metadata,
and `connector_id` live on that grant row.

## Persistence

Live grants and CSRF state use tables in the **application catalog SQLite**
database (`DOCUMENT_CATALOG_SQL_PATH`, default `data/catalog/catalog.sqlite`):

- `jira_oauth_grants` — one row per workspace (`UNIQUE(workspace_id)`), PK
  `(workspace_id, connector_id)`
- `jira_oauth_states` — hashed `nonce_digest` rows bound to
  `(user_id, workspace_id, expires_at)`; consume is atomic and single-use

`JIRA_OAUTH_TOKEN_PATH` is retained only as the **legacy JSON import source**
during the compatibility period. `JIRA_OAUTH_STATE_PATH` is **deprecated** and
ignored for live CSRF state. `JIRA_OAUTH_STATE_TTL_SECONDS` still applies.

This SQLite deployment is **single-host / single-instance only**. Multi-replica
shared OAuth persistence remains out of scope
([#271](https://github.com/mahmoudazaid/Kernector/issues/271) /
[#270](https://github.com/mahmoudazaid/Kernector/issues/270)).

## Legacy JSON migration / reconnect

The previous JSON grant file combined credential, site/projects, and sync
metadata. On first use of the SQL stores, when
`DOCUMENT_CATALOG_WORKSPACE_ID` resolves to a trusted workspace and that
workspace has no grant row, Kernector attempts a **fail-closed, one-time
import** of `JIRA_OAUTH_TOKEN_PATH`.

Rules:

- Existing SQL rows for the trusted workspace are never overwritten.
- Malformed, empty, or unreadable JSON is left on disk; no partial import —
  **reconnect** through the Hub OAuth flow.
- After a successful committed insert, the legacy file is deleted so tokens
  are not left on disk outside the catalog store.
- If no trusted workspace or catalog path is available, leave the JSON in place
  and reconnect.

## Field ownership

| Concern | Owner |
| --- | --- |
| Tokens, account name, reauthorization | Grant row (`workspace_id`, `connector_id`) |
| Selected site, project keys, `last_sync_*` | Same grant row |
| CSRF state | Hashed digests in catalog SQLite |
| Test Design Jira Cloud reads (#423) | Same workspace-scoped grant |

Tracked by [#451](https://github.com/mahmoudazaid/Kernector/issues/451).

## Deployment OAuth application (#570)

Cloud **client_id / client_secret / redirect_uri / frontend_redirect** for Hub
OAuth start, callback, and refresh come from the deployment OAuth app store
(Settings → Jira or `migrate_env_jira_oauth`), not from `JIRA_OAUTH_CLIENT_*`
at runtime. See [system-jira-oauth-apps.md](system-jira-oauth-apps.md).
Leftover env cleanup is [#572](https://github.com/mahmoudazaid/Kernector/issues/572).
