# System Jira OAuth apps (deployment settings)

Tracked by [#570](https://github.com/mahmoudazaid/Kernector/issues/570) (Story D).

## What changed

Runtime Jira **OAuth application** settings (Cloud and Data Center) resolve only
from the catalog database + CredentialStore. Process env
(`JIRA_OAUTH_CLIENT_*`, `JIRA_DC_OAUTH_*`) is **not** used for Hub
start/callback/refresh after cutover. Residual env loaders are cleaned up in
[#572](https://github.com/mahmoudazaid/Kernector/issues/572).

Workspace status no longer returns `mode`; clients use workspace `edition`
from configuration/status.

Data Center base URLs must be **HTTPS**. Hub `PUT .../configuration` rejects
`http://` (including re-PUT of a grandfathered HTTP URL). Shared resolve blocks
outbound Hub / Test Design / MCP / Xray Server use of saved `http://` URLs even
when `JIRA_DC_ALLOW_HTTP` is set.

## Operator cutover sequence

Do this **before** relying on a build that has the DB-only OAuth flip:

1. Ensure the credential vault master key is configured
   (`WORKSPACE_CREDENTIAL_MASTER_KEY`).
2. Import or configure apps:
   - **Migrate CLI (fill-gaps):**  
     `uv run python -m presentation.cli.migrate_env_jira_oauth`  
     Seeds missing Cloud/DC apps from env. Never overwrites saved rows or
     secrets. Partial env for an edition is skipped (no half-row). Process
     env is still v1 Cloud/DC exclusive (`load_settings`), so migrate Cloud
     and Data Center apps in **separate** CLI runs (do not set
     `JIRA_OAUTH_CLIENT_*` together with `JIRA_DC_BASE_URL` /
     `JIRA_DC_TOKEN`). Data Center OAuth migrate also requires
     `JIRA_DC_BASE_URL` alongside the three `JIRA_DC_OAUTH_*` values.
   - **Or Settings UI:** System Admin → Settings → Jira (`/settings/jira`) —
     Cloud and Data Center cards. Secrets are write-only; key hints never reveal
     secret characters.
3. Confirm each needed edition shows complete non-secret fields + secret present
   (key hint / `complete: true` on `GET /api/v1/system/jira/oauth-apps`).
4. Deploy / enable the Story D build that resolves OAuth apps from the store only.
5. Workspace Admins connect Hub OAuth/PAT as usual. DC PAT connect does **not**
   require a complete DC OAuth app.

## Admin API

Prefix `/api/v1/system/jira` (requires `system.settings.manage`; CSRF on writes):

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/oauth-apps` | List Cloud + DC safe cards |
| `GET` | `/oauth-apps/{edition}` | One card (`cloud` \| `data_center`) |
| `PUT` | `/oauth-apps/{edition}` | Upsert non-secrets; omit `client_secret` to keep |
| `POST` | `/oauth-apps/{edition}/rotate-secret` | Replace secret only |

## Completeness

Per edition, complete only when `client_id`, `redirect_uri`, `frontend_redirect`,
and an active vaulted `client_secret` are all present. Incomplete → OAuth
start/callback/refresh fail closed for that edition.
