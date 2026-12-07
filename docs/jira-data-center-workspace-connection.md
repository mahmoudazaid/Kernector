# Jira Data Center: per-workspace Hub credentials (catalog SQLite)

Tracked by [#452](https://github.com/mahmoudazaid/Kernector/issues/452) and
Hub Connect [#348](https://github.com/mahmoudazaid/Kernector/issues/348).

## Credential modes (explicit)

Two modes are supported. They never mix on a single operation:

| Mode | When | Credential source |
| --- | --- | --- |
| **Hub** | Product HTTP `/api/v1/connectors/jira/*`; Hub composition APIs; **Test Design** Jira source (#568); MCP / Xray / HTTP Xray export / `configured_connectors` (#569) | Workspace Hub edition/base URL + catalog SQLite vault rows (`SecretCrypto`) |
| **Env** | Explicit headless/local #346 composition (`data_center.status`, `put_selection`, `sync`, …) and oneshot backfill | `JIRA_DC_TOKEN` in process settings + JSON state at `JIRA_DC_STATE_PATH` |

Hub product routes and Test Design **never** fall back to `JIRA_DC_TOKEN`.
Missing Hub credentials mean setup/reconnect for that workspace only. Env mode
**never** reads or writes Hub SQL rows. `JIRA_DC_TOKEN` may still sit beside
complete DC OAuth as the separate #346 service-account fallback. Upgrading an
env-only deployment does **not** copy the env token into the Hub vault—select
the workspace edition, set the Data Center URL, and Connect (OAuth or PAT) in
the Hub before Test Design `provider: "jira"` succeeds.

### Cloud vs Data Center (v1)

Cloud OAuth (`JIRA_OAUTH_CLIENT_*`) and Data Center (`JIRA_DC_*`) remain
**mutually exclusive at deployment** for v1. That is a deployment constraint,
not a permanent domain invariant—future `connector_type` / Settings work may
allow both.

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

## Hub HTTP and status flags (#348 / #567)

Hub product routes use workspace SQL configuration plus the trusted caller
`workspace_id`. Runtime Hub connect does **not** require process
`JIRA_DC_BASE_URL` or `JIRA_DC_TOKEN`. Test Design (#568), MCP / Xray product
paths, HTTP Xray export, and `configured_connectors` (#569) resolve edition,
URL, and credentials through the shared Hub resolver for the trusted workspace.
Process `JIRA_DC_*` / JSON state remain only for **explicit headless/local**
entry points (`composition/jira/data_center.py`) and oneshot backfill — a
product call without trusted workspace context fails closed even when legacy
env/JSON is valid.

### #539 inventory disposition (#569)

| Surface | Disposition |
| --- | --- |
| MCP Test Design + Xray / file tools | Cutover — per-invocation MCP caller `workspace_id` |
| Xray HTTP export | Cutover — trusted caller workspace; no process-bound gate |
| Xray Cloud API key site | Process `XRAY_JIRA_CLOUD_ID` must match workspace Cloud `cloud_id` |
| Chat / SD `_xray_tool_collaborators` | Cutover — explicit `workspace_id` |
| `configured_connectors` | Cutover — Hub edition + Cloud grant / Hub credential |
| Env Hub `composition/jira/data_center.py` + JSON state | Remap — headless/local only |
| Google Drive export HTTP dependency | Remap — still process-bound via `get_test_design_drive_export_facade` |
| Google Drive `require_process_bound_*` (connector routes) | Remap — out of #569 |
| Story D OAuth app / insecure-HTTP | Done — see [system-jira-oauth-apps.md](system-jira-oauth-apps.md) (#570) |

| Flag | Meaning |
| --- | --- |
| `oauth_ready` / `dc_oauth_ready` | Complete deployment OAuth app in catalog + CredentialStore for that edition (not process env) |
| `pat_connect_available` | Hub Data Center PAT connect is available for this workspace (Cloud always `false`). Independent of OAuth app completeness. |

UI (#567): Connect modal always shows Data Center Base URL + PAT when that
edition is selected; it does not hide fields behind `pat_connect_available`.
Reconnect may still surface a PAT control when `pat_connect_available` is true.
Disconnect clears Hub credentials for the owning workspace (label is Disconnect,
not Remove).

- **Configuration** — `PUT .../configuration` persists `edition` and **HTTPS-only**
  Data Center `base_url` (HTTP rejected, including re-PUT of grandfathered HTTP).
  Saved `http://` URLs are blocked at the shared Hub resolve gate before outbound
  I/O; `JIRA_DC_ALLOW_HTTP` does not bypass product paths.
- **OAuth** — `GET .../oauth/start` and callback use the deployment Data Center
  OAuth app from Settings → Jira / migrate CLI. Unconfigured app redirects to
  Hub `jira=unconfigured` (not `409`). Frontend redirect comes from the stored
  app card (not process env).
- **PAT** — write-only `POST .../pat` with `{ "pat": "..." }` → `JiraStatusResponse`.
  Requires workspace `edition=data_center` and saved HTTPS base URL; probes `/myself`
  then `serverInfo` before persist; never echoes the secret or falls back to
  `JIRA_DC_TOKEN`. Independent of DC OAuth app completeness. Cloud edition returns
  `409` `jira_data_center_mode`.
- **Sites** — `/sites` and `PUT /site` stay Cloud-only (`409` in DC).
- **Status** — use `edition` only; status `mode` was removed (#570).

## OAuth state and PKCE

`issue` / `consume` are expiring and single-use. Consume requires the same
`(user_id, workspace_id, configured_instance_id, connector_id)` binding that
was issued. Cross-workspace or cross-instance replay fails. Forward migration
`024` retains an **encrypted PKCE `code_verifier`**; `consume` returns
`connector_id` + plaintext verifier for the token exchange (never from client
query params). Authorize URLs never include `client_secret`.

## Refresh

Hub OAuth list/selection/sync/validate refresh expired access tokens (and one
auth-failure retry) via `/rest/oauth2/latest/token`. HTTP refresh runs outside
the SQLite write lock; rotated access/refresh persist atomically. Concurrent
refresh keeps the already-rotated stored pair. Invalid grant marks **only that
workspace** `reauthorization_required`. Transient refresh failures leave the
credential. Refresh never falls back to PAT or `JIRA_DC_TOKEN`.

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

## Composition entry points

Hub (product HTTP + Hub APIs): `start_hub_oauth`, `complete_hub_oauth`,
`submit_hub_pat`, `validate_hub_credential`, `hub_status`, `hub_list_projects`,
`hub_get_selection`, `hub_put_selection`, `hub_sync`, `hub_reconnect`,
`hub_disconnect`, `rebind_purge_hub`.

Env (headless/local #346 only): `status`,
`list_projects`, `get_selection`, `put_selection`, `sync`, `disconnect`.
