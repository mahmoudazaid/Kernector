# GitHub OAuth: per-workspace grant and state (SQLite)

## Ownership model

Kernector stores a **workspace-owned** GitHub OAuth grant. The trusted server-side
`workspace_id` from [#447](https://github.com/mahmoudazaid/Kernector/issues/447)
is the only grant key. Client-supplied workspace identifiers are never
authorization input.

Each workspace may connect a distinct GitHub account. Multi-repository selection
from [#388](https://github.com/mahmoudazaid/Kernector/issues/388) lives on the
same grant row and is therefore isolated per workspace.

## Persistence

Live grants and CSRF state use SQLite at
`GITHUB_OAUTH_TOKEN_PATH` with the `.sqlite` suffix (for example
`data/github-oauth-connection.sqlite`).

- Grant rows are keyed by `workspace_id`.
- OAuth `state` values are stored as unique hashed `state_digest` rows bound to
  `user_id`, `workspace_id`, and `expires_at`. Concurrent login flows are
  supported; consume is atomic and single-use.
- `GITHUB_OAUTH_STATE_PATH` is **deprecated** and ignored for live state storage.
  `GITHUB_OAUTH_STATE_TTL_SECONDS` still applies.
- This SQLite store is **single-host / single-instance only**. Multi-replica
  shared OAuth persistence remains out of scope
  ([#271](https://github.com/mahmoudazaid/Kernector/issues/271) /
  [#270](https://github.com/mahmoudazaid/Kernector/issues/270)).

## Legacy JSON migration / reconnect

The previous JSON grant file combined credential, selection, and sync metadata.

Import runs **only** when `GITHUB_OAUTH_LEGACY_IMPORT_WORKSPACE_ID` is set to the
trusted workspace that should receive the legacy grant. There is no silent
import on first request.

Rules:

- If that workspace already has a SQLite row, import is a no-op (never overwrite).
- Malformed JSON is left on disk; no partial import.
- JSON is unlinked only after a successful committed insert into SQLite.
- When the env var is unset, leave the JSON file in place and **reconnect** via
  the Hub OAuth flow, then re-select repositories/projects.

## Field ownership

| Concern | Owner |
| --- | --- |
| Tokens, account login, reauthorization | Grant row (`workspace_id`) |
| Multi-repo selection, project selection, `connector_id`, `last_sync_*` | Same grant row |
| CSRF state | Hashed digests in the same SQLite file |

Tracked by [#449](https://github.com/mahmoudazaid/Kernector/issues/449).
