# Jira Data Center: per-workspace Hub credentials (catalog SQLite)

Tracked by [#452](https://github.com/mahmoudazaid/Kernector/issues/452). Hub
Connect UX and HTTP routes remain [#348](https://github.com/mahmoudazaid/Kernector/issues/348).

## Credential modes (explicit)

Two modes are supported. They never mix on a single operation:

| Mode | When | Credential source |
| --- | --- | --- |
| **Hub** | Composition Hub APIs (`start_hub_oauth`, `submit_hub_pat`, `hub_status`, …) | Workspace-scoped catalog SQLite rows encrypted with `SecretCrypto` |
| **Env** | Existing #346 composition (`status`, `put_selection`, `sync`, …) | `JIRA_DC_TOKEN` in process settings + JSON state at `JIRA_DC_STATE_PATH` |

Hub mode **never** falls back to `JIRA_DC_TOKEN` when a Hub grant is missing or
rejected. Missing Hub credentials mean setup/reconnect for that workspace only.
Env mode **never** reads or writes Hub SQL rows.

## Ownership and trust

Trusted server-side `workspace_id` from
[ADR 0014](adr/0014-trusted-workspace-context.md) / [#447](https://github.com/mahmoudazaid/Kernector/issues/447)
is the only workspace authorization key. Client-supplied workspace identifiers
are not authorization input.

Each Hub credential row is identified by
`(workspace_id, configured_instance_id, connector_id)` with
**one active Hub connection per workspace** (`UNIQUE(workspace_id)`).

### `configured_instance_id` vs live `instance_id`

- **`configured_instance_id`** — stable hash of the admin-approved
  `JIRA_DC_BASE_URL` (`configured_instance_id()` in
  `infrastructure.connectors.jira.data_center`). Used as the store key, OAuth
  state binding, and encryption AAD. Never taken from a per-request URL.
- **Live `instance_id`** — Jira `serverId` (or client URL fallback) from
  `server_info()`. Stored as site metadata for documents and display. Not the
  credential authorization key.

## Persistence

Live Hub credentials and OAuth CSRF state use tables in the **application
catalog SQLite** database (`DOCUMENT_CATALOG_SQL_PATH`):

- `jira_dc_credentials` — encrypted secret envelope (`secret_ciphertext`,
  `secret_nonce`, `encryption_key_version`) plus selection/sync metadata
- `jira_dc_oauth_states` — hashed `nonce_digest` rows bound to
  `(user_id, workspace_id, configured_instance_id, connector_id, expires_at)`

Requires the credential vault master key (`WORKSPACE_CREDENTIAL_MASTER_KEY` /
`CredentialVaultSettings`) so `SecretCrypto` can encrypt Hub secrets at rest.
AAD binds `workspace_id`, `configured_instance_id`, and `connector_id`.
PAT, OAuth access tokens, and refresh tokens are never stored as plaintext
columns; public `load` / status views expose metadata only.

This SQLite deployment is **single-host / single-instance only**. Multi-replica
shared persistence remains out of scope
([#271](https://github.com/mahmoudazaid/Kernector/issues/271) /
[#270](https://github.com/mahmoudazaid/Kernector/issues/270)).

`VACUUM` is **optional operator maintenance** for catalog file size / freelist
compaction. Hub credential safety does **not** depend on running `VACUUM`
after clear or reauth: plaintext never enters the DB file, so freelist residue
cannot expose PAT or OAuth tokens.

## Secrets boundary

- **API / status / public views** — write-only for PAT and OAuth tokens; no
  secret fields on `JiraDataCenterCredentialView`; redacted `repr`.
- **Trusted composition** — narrow `reveal` / `secrets()` path for validate,
  sync, and refresh only (connector execution path).
- Wrong master key or tampered ciphertext fails closed on reveal; metadata
  `load` still returns the non-secret row.
- Secrets must not appear in logs, HTTP responses, exceptions, document
  metadata, audit payloads, frontend code, or chat history.

## OAuth state

`issue` / `consume` are expiring and single-use. Consume requires the same
`(user_id, workspace_id, configured_instance_id, connector_id)` binding that
was issued. Cross-workspace or cross-instance replay fails.

## URL change / rebind

If admin `JIRA_DC_BASE_URL` yields a different `configured_instance_id` than the
stored Hub row, loads raise `JiraDataCenterInstanceRebindRequiredError`. Call
`rebind_purge_hub` (or `hub_disconnect`) to clear Hub credentials, related OAuth
state, and connector documents for that workspace, then connect again. Secrets
are never remapped to the new URL automatically.

## Reconnect and disconnect

- **Reconnect** — clears the secret envelope and sets
  `reauthorization_required` without decrypting ciphertext, so a rotated vault
  master key can still recover without disconnecting. Project selection is kept.
- **Undecryptable ciphertext** — `reveal` / Hub validate-sync paths map decrypt
  failure to reauthorization required; `hub_status` reports reconnect rather than
  ready but does **not** clear ciphertext (a temporary vault misconfig must not
  destroy Hub credentials). Explicit `hub_reconnect` / replace discards secrets.
  Replace via Hub PAT/OAuth using metadata from `load()` (not decrypt).
- **Disconnect** — retry-safe: clear credential row, clear OAuth state for that
  connection, purge that workspace’s Jira documents; a second call is a no-op.

## Field ownership

| Concern | Owner |
| --- | --- |
| Encrypted OAuth/PAT material | Hub credential row |
| Selected live site, project keys, `last_sync_*` | Same Hub row |
| CSRF state | Hashed digests in catalog SQLite |
| Env service-account token | Process settings only (#346) |
| Env selection/sync metadata | JSON `JIRA_DC_STATE_PATH` (#346) |

## Composition entry points (#348 wiring, no HTTP in #452)

Hub: `start_hub_oauth`, `complete_hub_oauth`, `submit_hub_pat`,
`validate_hub_credential`, `hub_status`, `hub_put_selection`, `hub_sync`,
`hub_reconnect`, `hub_disconnect`, `rebind_purge_hub`.

Env (#346): `status`, `list_projects`, `get_selection`, `put_selection`, `sync`,
`disconnect`.
