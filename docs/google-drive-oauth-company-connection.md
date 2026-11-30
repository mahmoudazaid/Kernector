# Google Drive OAuth: company/deployment-owned connection

## Ownership model

Kernector stores a **company/deployment-owned** Google Drive OAuth connection.
An Admin is an authorized actor who manages that connection; Admin is not the
OAuth subject or credential owner.

Each connection has a stable opaque `connection_id`. Workspace selection and
access are stored separately and keyed by trusted `(workspace_id, connection_id)`.
Project association of selected Drive folders/files reuses
[#372](https://github.com/mahmoudazaid/Kernector/issues/372)
`SourceScope` / `SourceAssociationRepository` — there is no parallel project
folder-binding store.

## Current deployment assumption

This release assumes a **single-company / single-deployment** host. Real
multi-company support requires a future organization/tenant identity and is
explicitly out of scope here.

Persistence is single-host SQLite. Multi-replica shared OAuth persistence remains
out of scope ([#271](https://github.com/mahmoudazaid/Kernector/issues/271) /
[#270](https://github.com/mahmoudazaid/Kernector/issues/270)).

## Field ownership

| Concern | Owner |
| --- | --- |
| Tokens, account metadata, granted scopes, reauthorization | Drive OAuth connection (`connection_id`) |
| Selected folders and files, `last_sync_*` | Workspace Drive selection (`workspace_id`, `connection_id`) |
| Project binding of a selected folder/file | `#372` `SourceAssociation` via `SourceScope` |
| Outbound export destinations | `composition/drive_export/destination_store.py` (unchanged; shares only the OAuth credential) |

Folder and individual-file selections are both preserved.

## Legacy JSON migration / reconnect

The previous JSON grant file combined credential, selected folders/files, and
sync metadata. On first use of the SQLite stores, Kernector performs a
**fail-closed, idempotent one-time import** into:

- the shared connection row under the default `connection_id`
- the current trusted workspace's selection row

Rules:

- Malformed legacy JSON is ignored (no partial import).
- Import targets the configured trusted workspace only.
- **No automatic project association** is created when a project cannot be
  determined safely.
- If import cannot run (for example, no trusted workspace), reconnect through
  the Admin-managed OAuth flow and re-select Drive roots.

## Trusted context and release gate

- Trusted caller/workspace context: [#447](https://github.com/mahmoudazaid/Kernector/issues/447).
  Client-supplied `workspace_id` / `connection_id` are never authorization input.
- Related identity protection: [#383](https://github.com/mahmoudazaid/Kernector/issues/383).
- Before exposing company connection management to end users, ship the
  connector-authorization Story and [#456](https://github.com/mahmoudazaid/Kernector/issues/456).

Tracked by [#269](https://github.com/mahmoudazaid/Kernector/issues/269).
