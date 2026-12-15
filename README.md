# Kernector

Showcase: [Kernector: reviewed test cases from user story](https://showcase.turingcollege.com/project/4c183de0-867c-470c-9bd2-ded181fc15a7).

![Kernector overview](docs/images/kernector-overview.png)

Kernector helps QA engineers turn a GitHub Issue or a Jira issue into reviewed test cases. Deciding what to test and writing those cases by hand is slow, and the cases drift as the issue changes; pasting the issue into a generic chatbot is faster, but the output is ungrounded and unreviewed. In chat, the engineer sends a GitHub Issue URL or a Jira key, keeps or drops the suggested coverage, and chooses manual or Cucumber for each test. Kernector reads the issue live, writes the cases only after that selection, and stops without writing if the issue has changed. The engineer can then export the cases as a file or create them as Xray tickets. The same workflow is available over MCP.

Kernector is a domain-agnostic knowledge platform built around a shared ingest and retrieval pipeline. Uploaded TXT, Markdown, and PDF files, seed JSON corpora, the Google Drive connector, the GitHub connector, and the Jira connector normalize into `SourceDocument`; the core then chunks, embeds, stores, and retrieves with provenance so answers can cite what they used. Domain vocabulary stays out of the reusable core. Optional packs supply business meaning. Other provider connectors (for example Confluence) are planned, not shipped. The default seed corpus at `data/knowledge/documents.json` is neutral. Story Intelligence samples under `data/knowledge/packs/story-intelligence/` demonstrate a content pack without defining platform requirements.

Architecture and layering are described in [ARCHITECTURE.md](ARCHITECTURE.md). Design decisions are indexed in [docs/adr/README.md](docs/adr/README.md); governance and extension standards are [ADR 0017](docs/adr/0017-architecture-governance-and-extension-standards.md); client-mediated work-item execution and external MCP capability verification are [ADR 0018](docs/adr/0018-client-mediated-work-item-execution.md). AI coding agents must follow [AGENTS.md](AGENTS.md). The seed corpus format is in [data/knowledge/README.md](data/knowledge/README.md).

## How the platform is structured

Dependency arrows point inward toward `domain`. Presentation never owns business logic; infrastructure never imports application use cases; packs never reach into composition or the Next.js UI.

![Kernector architecture](docs/images/kernector-architecture.png)

`domain/` holds entities, validation, and port protocols and imports only the standard library. `application/` implements use cases such as ingest, rewrite-and-retrieve, grounded ask, and tool invocation, speaking to the outside world only through those ports. `infrastructure/` supplies concrete adapters — Chroma vector storage, in-memory BM25, PDF/text loaders, catalog JSON, and LLM provider clients. `packs/` are optional executable modules. Today `packs/software_delivery/` is
enabled via `DOMAIN_TOOL_PACKS`; chat `build_tools()` stays Drive-only when
wired (#285 scaffolding retirement). The shared Streamable HTTP MCP adapter
(`presentation/mcp`, #320) exposes `core.search_knowledge` and allowlisted
pack tools from `build_mcp_tools()`, starting with Test Design (#338).
`composition/` is the sole
wiring root: it loads settings, constructs adapters, activates enabled packs
through an explicit allowlist, and hands typed services to the UI.
`presentation/` hosts the FastAPI HTTP adapter, MCP adapter,
and CLI entrypoints; it calls through composition and must not construct
infrastructure or import packs directly. The interactive UI is Next.js under
`web/`, talking HTTP to FastAPI.

This split keeps the UI replaceable and prevents ticket- or SDLC-shaped types from re-entering the shared contracts. New product behavior arrives as a pack, not as a fork of the core pipeline. New source kinds arrive as additional adapters that emit `SourceDocument`. Implemented sources today are file upload, the on-disk seed JSON loader, Google Drive, GitHub (Hub OAuth plus CLI PAT), Jira Cloud (Hub OAuth), and Jira Data Center / Server (server-side Personal Access Token).

## Knowledge path from source to cited answer

Normalized documents follow one pipeline whether they arrived as an upload, a seed JSON row, a Google Drive file, a GitHub repo/Issue document, or a Jira issue. Additional connector payloads are planned behind the same `SourceDocument` boundary.

![Knowledge pipeline](docs/images/kernector-knowledge-pipeline.png)

After chunking and embedding, passages land in Chroma with metadata that preserves source identity. When hybrid search is enabled, the same corpus also feeds a BM25 lexical index; retrieval fuses the two channels with a configurable alpha weight (`alpha * BM25 + (1 - alpha) * vector`), then keeps provenance on each hit. Grounded ask attaches retrieved chunks as context. Next.js chat renders citations from `Citation` as source ID, source type, optional chunk index, and quote — not page or section links.

When `DOMAIN_TOOL_PACKS` includes `software-delivery`, composition still wires the pack ask path, but with scaffolding tools retired (#285) every General-mode query stays on the ordinary RAG path. Intent matching returns `None` until a real tool and policy land under `packs/software_delivery/tools/`.

## Self-hosted Docker Compose

For a one-command install (API + UI + MCP with durable SQLite/Chroma volumes):

```bash
cp .env.example .env   # set ADMIN_API_TOKEN and AUTH_CSRF_KEY
docker compose up -d --pull always
```

See [docs/self-hosted-docker.md](docs/self-hosted-docker.md).  
**Warning:** `docker compose down -v` deletes local data.

## Next.js + FastAPI local workflow

Next.js is the interactive UI; it talks HTTP to the FastAPI adapter under
`presentation/http/`, which wires through composition. Copy
[`.env.example`](.env.example) to `.env` for Python/HTTP flags (no secrets
committed). Next public vars: [`web/.env.example`](web/.env.example) →
`web/.env.local`.

| Process | Default URL | Command |
| --- | --- | --- |
| FastAPI | `http://127.0.0.1:8000` | `HTTP_DEV_CORS=true uv run uvicorn presentation.http.app:app --reload` |
| Next.js | `http://localhost:3000` | `cd web && npm ci && npm run dev` |

**Startup order:** start FastAPI first (browser calls need the API + CORS),
then Next.

### Run the HTTP API

FastAPI adapter under `presentation/http/`. Development CORS for the Next.js
origin is enabled only when `HTTP_DEV_CORS` is truthy
(`1` / `true` / `yes` / `on`). Optional `HTTP_CORS_ORIGINS` (default
`http://localhost:3000`; `*` is rejected). Both flags load through Settings /
`.env` like other config.

```bash
HTTP_DEV_CORS=true uv run uvicorn presentation.http.app:app --reload
```

Or set the same keys in `.env`, then:

```bash
uv run uvicorn presentation.http.app:app --reload
```

- Unversioned ops: `GET /health`
- Runtime contract: `GET /api/v1/settings` (providers, enabled packs, shared constraints)
- Grounded chat: `POST /api/v1/chat/ask`
- Documents: `GET/POST /api/v1/documents`, `POST /api/v1/documents/{source_id}/version`, `DELETE /api/v1/documents/{source_id}`
- OpenAPI: `GET /openapi.json` (also `/docs`)

See [ADR 0005](docs/adr/0005-consolidate-runtime-contract-on-settings.md) for
why `/api/v1/settings` owns client bootstrap state and why `/capabilities` was
retired.

### Local user auth (#182) and workspace access (#446)

Bootstrap the first accounts with the CLI (no public HTTP register, no
`--password` flag). After sign-in, operators with `system.users.manage` manage
local users from Hub **User Management** (`/users`, nav **Users**) (#454): create, disable,
reactivate, password reset, and system-scoped roles/grants. The CLI writes to
whatever `AUTH_SQL_PATH` the process sees — host `.venv` and Docker Compose do
**not** share a database.

**Local `uv` / API on the host** (reads `AUTH_SQL_PATH` from `.env`, default
`data/auth/auth.sqlite`):

```bash
uv run python -m presentation.cli.create_user --username alice
```

Grant workspace membership plus **explicit** project access (requires
`DOCUMENT_CATALOG_WORKSPACE_ID`):

```bash
uv run python -m presentation.cli.grant_workspace_access \
  --username alice --project-id prj_one --project-id prj_two

# Snapshot every project present in the bound workspace right now.
# On an empty catalog this grants membership only. Use --role workspace_admin
# so the operator can create the first project via authenticated HTTP:
uv run python -m presentation.cli.grant_workspace_access \
  --username alice --all-existing-projects --role workspace_admin
```

**Docker Compose:** create the user inside the API container so it lands in
`/data/auth/auth.sqlite` on `kernector-data`. Host `uv run … create_user`
will not unlock Hub login after `docker compose up`. See
[Self-hosted Docker](docs/self-hosted-docker.md#first-user-required-to-sign-in):

```bash
docker compose exec api python -m presentation.cli.create_user --username alice
docker compose exec api python -m presentation.cli.grant_workspace_access \
  --username alice --all-existing-projects --role workspace_admin
```

Omitting both `--project-id` and `--all-existing-projects` is an error — it
never means access to every project. Active membership alone does not grant
projects; each grant is stored explicitly (#446). Permission/RBAC evaluation
is #456 (ADR 0016). Trusted HTTP/MCP callers and authorization-before-retrieval
are #447 (ADR 0014); that story unblocks #269 and #449.

Sign in at `/login`. Browser traffic to FastAPI (auth, preferences, and
product `/api/v1/*` routes) goes through the Next.js same-origin BFF so the
`kernector_session` cookie is forwarded. See
[ADR 0013](docs/adr/0013-local-user-auth-and-preferences.md) and
[ADR 0014](docs/adr/0014-trusted-workspace-context.md). The Hub requires a
session for every product page; FastAPI product routes also require
membership-backed trusted callers.

### Run the MCP Streamable HTTP server

Coding assistants (Cursor, Claude Code, etc.) remain the agents. Kernector’s
MCP adapter supplies **allowlisted, project-bound tools** — not a second chat
LLM answer. Access uses **per-profile bearer tokens** (#324), not a shared
`MCP_AUTH_TOKEN` (removed; do not set it — it no longer authenticates).

```bash
export ADMIN_API_TOKEN=admin-dev-token   # management API + Admin UI BFF only
export MCP_ALLOWED_HOSTS=127.0.0.1:8100,localhost:8100
export MCP_ALLOWED_ORIGINS=  # optional; missing Origin allowed for non-browser clients
export DOMAIN_TOOL_PACKS=software-delivery   # required for Test Design tools
export DOCUMENT_CATALOG_WORKSPACE_ID=local
# DOCUMENT_CATALOG_SQL_PATH defaults to data/catalog/catalog.sqlite
uv run uvicorn presentation.mcp.app:app --host 127.0.0.1 --port 8100
```

Create a profile (and copy the one-time token) via Admin UI
[`/settings/mcp`](web/app/settings/mcp/page.tsx) or
`POST /api/v1/admin/mcp/profiles` with `Authorization: Bearer ${ADMIN_API_TOKEN}`.
Profiles bind a trusted `workspace_id` + `project_id` and a **default-deny**
allowlist. Only hashed tokens are stored; plaintext appears once on
create/rotate.

- Endpoint: `http://127.0.0.1:8100/mcp` (profile Bearer required)
- Health: `GET http://127.0.0.1:8100/healthz` (public)
- Auth is **profile-scoped bearer** (hashed at rest), **not** full
  [MCP Authorization / OAuth 2.1](https://modelcontextprotocol.io/specification/latest/basic/authorization).
  Clients that require OAuth discovery are unsupported in Phase 1.
- **Interim Admin gate:** `ADMIN_API_TOKEN` protects `/api/v1/admin/mcp/*`.
  Fail closed when unset. Never put it in `NEXT_PUBLIC_*` or browser storage;
  the Next.js BFF under `/api/v1/admin/mcp/*` injects it server-side. Use HTTPS
  for any remote deployment. UI hiding is not a security boundary.
  System AI Settings use `system.settings.manage` (#36 /
  [ADR 0016](docs/adr/0016-permission-catalog-and-rbac.md)); MCP admin routes
  still use `ADMIN_API_TOKEN` until broader admin RBAC. End-user sign-in is
  #182 ([ADR 0013](docs/adr/0013-local-user-auth-and-preferences.md)).
- **Isolation:** `core.search_knowledge` stays unavailable on MCP profiles
  until workspace isolation (#257 / #377). When invoked, it accepts optional
  `project_id`, bounded `identifiers[]` (exact external-key lookup merged
  ahead of hybrid hits), and `contexts[]` (#373). Omitting those args keeps
  query-only behaviour. `core.project_list` returns only the profile’s bound
  project. Allowlisting never bypasses HITL for side-effect tools
  ([ADR 0010](docs/adr/0010-mcp-side-effect-tools-shared-registry-hitl.md)).
- Test Design tools (#338) appear only when the pack is enabled **and** the
  profile allowlists their ids. See the
  [pack README](packs/software_delivery/README.md#test-design-over-mcp-338).
- Project technology profile (#387 / #429): allowlist
  `software_delivery.project_profile` when needed. See the
  [pack README](packs/software_delivery/README.md#project-technology-profile-387--429).

**Migration from `MCP_AUTH_TOKEN`:** create an access profile for each client,
allowlist only the tools it needs, and replace the shared secret in Cursor /
Claude Code with the profile token. Revoke or rotate via Admin UI.

**Cursor** (`mcp.json` — paste the one-time profile token; never commit it).
Use `url` + `headers` only (no `"type": "http"`). Register kernector in
**either** user or project mcp.json, not both (dual entries race and
cancel). After editing project mcp.json, re-enable/approve kernector in
Settings → MCP:

```json
{
  "mcpServers": {
    "kernector": {
      "url": "http://127.0.0.1:8100/mcp",
      "headers": {
        "Authorization": "Bearer <profile-token>"
      }
    }
  }
}
```

**Claude Code** (same bearer; optional `"type": "http"`):

```json
{
  "mcpServers": {
    "kernector": {
      "type": "http",
      "url": "http://127.0.0.1:8100/mcp",
      "headers": {
        "Authorization": "Bearer <profile-token>"
      }
    }
  }
}
```

Leave `MCP_ALLOWED_ORIGINS` empty for local Cursor (defaults allow
`Origin: null` / `vscode-webview://cursor` / localhost). A non-empty list is
exact-match only; an unmatched Origin returns 403. Unauthorized responses
omit `WWW-Authenticate` so Cursor does not enter an OAuth cancel path.
Full MCP OAuth client flows are out of scope.

Out of scope: remote MCP consume (#184), full MCP OAuth, multi-user RBAC
(#36/#182), solving #257 index isolation, live provider tools (#326/#327),
`kernector_ask`.

**Dev vs production CORS:** leave `HTTP_DEV_CORS` unset/false in production
unless you intentionally set an explicit `HTTP_CORS_ORIGINS` allowlist. Never
use `*`. `NEXT_PUBLIC_*` values are baked into the Next.js build — set
`NEXT_PUBLIC_API_BASE_URL` in the build environment before `npm run build`.

### Run the Next.js web shell

The App Router foundation lives in [`web/`](web/) (Node 22+, npm). See
[`web/README.md`](web/README.md) for full details.

```bash
# API with CORS for the Next.js origin (required for Chat / Settings / Documents from the browser)
HTTP_DEV_CORS=true uv run uvicorn presentation.http.app:app --reload

# separate terminal
cd web
npm ci
npm run dev   # http://localhost:3000
```

Public env (optional overrides in `web/.env.local`): `NEXT_PUBLIC_APP_NAME`,
`NEXT_PUBLIC_API_BASE_URL` (defaults to `http://127.0.0.1:8000`),
`NEXT_PUBLIC_SITE_URL` (defaults to `http://localhost:3000`; used as
`metadataBase` for Open Graph URLs).

With both processes up, configure deployment models under `/settings/providers`
and `/settings/ai-defaults`, tune personal temperature / max tokens / top_p at
`/settings`, and use `/chat` for grounded ask (history, citations, tools-used,
projected tool results). Chat sends generation knobs only; provider/model come
from System AI Defaults.
Conversations live under `kernector:conversations:v1` (id, title, updatedAt,
messages, draft, runStatus, requestStartedAt, runHeartbeatAt, unread);
`kernector:active-session:v1` stores only `activeConversationId`. `/chat` is a
landing page (empty composer + Chats list — never a transcript); submitting
creates a thread, sets `runStatus: pending`, navigates to `/chat/{id}`, and runs
the ask through a client-side conversation run coordinator keyed by that id so
late responses always append to the originating conversation. Pending/unread/failed
status shows on Chats rows; opening a thread clears unread. Use the main Chat nav
item to return to the landing page. Legacy `kernector:chat-messages:v1` (and
pre-#246 session payloads with messages) are migrated once into the conversations
store; `kernector:conversations-migrated:v1` records that migration so a deleted
chat cannot be resurrected from the legacy mirror.

OpenAPI → TypeScript: from `web/`, `npm run api:generate`. Drift check:
`npm run api:check` (also run on PRs to `main`).

Other commands: `npm run build`, `npm run lint`, `npm run typecheck`, `npm test`.

### CI (pull requests to `main`)

Workflow: [`.github/workflows/ci.yml`](.github/workflows/ci.yml). Reproduce
locally (no provider API keys required):

```bash
uv sync --frozen && uv run pytest

cd web
npm ci
npm run lint && npm run typecheck && npm test && npm run build
npm run api:check   # needs uv at repo root
```

### Feature-migration readiness

Before adding or retargeting a Next.js + HTTP feature, use
[docs/migration-readiness.md](docs/migration-readiness.md).

### Troubleshooting

- **Next Chat/Settings fail / CORS errors** — Ensure FastAPI is up,
  `HTTP_DEV_CORS` is truthy, and the browser origin matches `HTTP_CORS_ORIGINS`
  (default `http://localhost:3000`).
- **OpenAPI contract drift** — `cd web && npm run api:generate`, then commit
  updated `openapi/openapi.json` and `lib/api/generated/schema.d.ts`.
- **Port already in use** — Stop the other process on 8000 / 3000, or pass an
  alternate port to uvicorn / `next dev`.
- **Embedding size / Chroma mismatch** — remove the local store and retry:
  `rm -rf data/chroma`.

## Hybrid search (optional)

Retrieval defaults to vector-only (Chroma cosine). To combine BM25 with vector
scores on the product retrieve path:

```bash
export HYBRID_SEARCH_ENABLED=true
export HYBRID_ALPHA=0.5   # BM25 weight; 1=BM25 only, 0=vector only
```

When hybrid is on, `RELEVANCE_THRESHOLD` remains a **raw cosine** eligibility
floor for the vector channel (applied before normalization/fusion). Hybrid hit
scores returned to ask/tool paths are fused ranking scores in `[0, 1]`, not
absolute relevance probabilities — do not retune the threshold against those
fused values. Lexical eligibility is token-overlap BM25. Metadata filters still
apply to both sides.

The FastAPI process caches one vector store (request deps) and reuses it for
chat retrieval and document create/replace/delete so the in-memory BM25 index
stays current without re-hydrating from Chroma on every request.

**Operation progress (#322 / [ADR 0019](docs/adr/0019-shared-operation-progress.md)).**
Long-running connector sync, document ingest, and chat ask/approval expose
pollable progress via `GET /api/v1/operations/{id}` when the client sends
`X-Kernector-Operation-Id` (UUIDv4) on the mutating POST. Progress is
**process-local**: run a single API worker for reliable polling. Multi-instance
shared progress is a follow-up blocked by #322 and #271.

## Upload and manage documents

Open Next.js `/documents` against FastAPI. SQL catalog writes are safe for
same-host processes on a local filesystem. Upload blobs
(`DOCUMENT_UPLOAD_BLOB_PATH`, default `data/uploads`) use `os.replace` plus a
per-path lock and are safe for same-host writers.

1. Start the FastAPI + Next stack above and open **Documents**.
2. Under **Upload**, choose one supported file: `.txt`, `.md`, `.markdown`, or `.pdf`.
3. Submit **Upload**. The app assigns a system-managed UUID source ID (never derived from the file name). An exact content match returns a `duplicate_content` conflict (Cancel or Keep Both). A matching file name with different content returns `version_candidates` (Cancel, per-row Replace, or Keep Both).
4. Under **Uploaded documents**, select a row to inspect status, chunk count, and the diagnostic source ID.
5. Use **Preview** for an inline viewer of the original upload bytes, or **Download** to save them.
6. To overwrite an existing upload, re-upload a file with the same name and confirm **Replace** on that row in the version-conflict dialog (same `source_id`; old chunks are replaced). Filenames never trigger replacement by themselves.
7. To remove a document, confirm and click **Delete** (vector chunks first, then the upload blob, then the catalog row).

Upload catalog metadata uses SQLite at `data/catalog/catalog.sqlite` by default
(`DOCUMENT_CATALOG_SQL_PATH`). Set `DOCUMENT_CATALOG_WORKSPACE_ID` in `.env`
before opening the catalog (case-sensitive `fullmatch` `[A-Za-z0-9_-]+`, at most
64 characters). `.env.example` ships `local` as a working default. Process
environment variables win over `.env` (`load_dotenv(override=False)`).

**Upgrading from the JSON catalog.** [#261](https://github.com/mahmoudazaid/Kernector/issues/261)
removes `JsonDocumentCatalog` and the migrate CLI. If you still have rows in
`data/catalog/uploads.json`, run the migrator on the **previous** release first
(`uv run python -m presentation.cli.migrate_document_catalog` with
`DOCUMENT_CATALOG_BACKEND=sql` and a valid workspace id), then upgrade. Before
starting the upgraded build, remove `DOCUMENT_CATALOG_BACKEND` and
`DOCUMENT_CATALOG_PATH` from `.env` (and the process environment). Non-blank
values fail when the catalog is built. Skipping migration leaves Chroma chunks
without listable catalog rows.

Verified official SQLite builds (3.51.3+, 3.50.7+ within 3.50, 3.44.6+ within
3.44) use WAL; other builds use rollback-journal with `BEGIN IMMEDIATE`. WAL
needs a local filesystem and same-host processes. To roll back a SQL catalog,
stop writers and restore from a SQLite-produced backup (`VACUUM INTO` or
`Connection.backup`) — do not splice a live `.sqlite` with WAL/SHM files.

Seed-corpus documents remain separate and do not appear in this list.

Create, replace, and delete run to completion before the UI refreshes, and the
outcome appears above the document list. A failure that left chunks or a catalog
row behind says so and names the action to retry; one that changed nothing says
only what went wrong.

If ingest fails because the store expects a different embedding size, follow
the [embedding-model rebuild](#changing-the-embedding-model) procedure. Removing
`data/chroma` alone is not enough: catalog rows would still look indexed.

## Sync documents from Google Drive

Google Drive has two connection strategies. Knowledge Hub uses **user OAuth**. The CLI (#196) still uses a **service account**. Do not enter Google credentials in Next.js.

### Knowledge Hub (user OAuth)

1. Enable the Google Drive API and create an OAuth **Web application** client.
2. Set the authorized redirect URI to exactly the **Hub** origin callback
   `http://localhost:3000/api/v1/connectors/google-drive/oauth/callback`
   (or your deployed Hub URL). The Hub BFF forwards the session cookie to
   FastAPI; do not point the provider at `:8000` directly. Re-register the
   URI with Google after changing it.
3. Set `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`,
   `GOOGLE_OAUTH_REDIRECT_URI`, and optionally `GOOGLE_OAUTH_FRONTEND_REDIRECT`
   (see [`.env.example`](.env.example)). Never commit those values.
4. Install the extra: `uv sync --extra google-drive`.
5. In Knowledge Hub, click **Connect**. Google owns account selection and consent.
6. After the callback, choose folders (recommended) or individual files, then
   **Add selection & sync**. That saves the scope and runs the first import.
   Later **Sync** refreshes only new or changed documents. **Change Drive
   selection** reopens the picker. **Disconnect** revokes the stored grant
   and leaves already indexed documents in place.

Tokens stay on the server (`GOOGLE_OAUTH_TOKEN_PATH`). The browser only sees
presentation fields (`connected`, account email, counts, selection names).
Scope is `https://www.googleapis.com/auth/drive.readonly` with offline access.
That **restricted** scope is required so a selected folder remains a durable
sync root: Kernector must list current descendants and files added later.
Google may require app verification and, when restricted-scope data is stored
or transmitted by the server, a security assessment. `drive.file` cannot
truthfully support recursive folder sync.

When the Software Delivery pack is enabled and Google OAuth is configured,
Connect also requests least-privilege
`https://www.googleapis.com/auth/drive.file` via incremental authorization
(`include_granted_scopes=true`) so Test Design can export Markdown into a
user-chosen Drive folder. List `drive.file` on the Google Cloud OAuth consent
screen before enabling export. Existing sync-only grants must re-consent once
before export succeeds; ingest/browse keep working on readonly alone.

A selected **folder** is a durable root (recursive, add/update-only). A selected
**file** tracks that exact Drive ID. Duplicate IDs are ingested once. Identity is
the Drive file ID; renames do not create a second catalog document. Moved,
trashed, deleted, inaccessible, and unsupported items are omitted from the next
listing and are **not** deleted from the catalog. Unchanged Drive `version`
(or `md5Checksum` / `modifiedTime` fallback) values skip download, chunking,
and embedding.

### CLI (service account)

1. Create a Google Cloud service account.
2. Enable the Google Drive API for that project.
3. Download the service-account JSON key.
4. Keep that key **outside the repository**.
5. Share the target Drive folder with the service-account email (Viewer is enough).
6. Set `GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE` and `GOOGLE_DRIVE_FOLDER_ID`
   (see [`.env.example`](.env.example)).
7. Install the optional extra and run:

```bash
uv sync --extra google-drive
uv run python -m presentation.cli.sync_google_drive
```

Exit codes:

| Code | Meaning |
| ---: | --- |
| `0` | Every listed document was ingested or skipped |
| `1` | At least one document failed, or the run aborted operationally |
| `2` | Connector or embedding configuration is invalid |

Supported files are the same as upload: `.txt`, `.md`, `.markdown`, and text-based `.pdf`. Google Docs are exported as Markdown. Sync is **direct-child-only** (no recursive folder walk) and **add/update-only** (files missing from Drive are not deleted from the catalog). Unchanged Drive `version` values are skipped. A changed version is re-embedded only when the text or content format changed; renames and moves report `metadata_updated=`, while re-ingests (including a rename that changes the format, such as `.txt` to `.md`) report `updated=` in the CLI (see [Incremental sync and re-embedding](#incremental-sync-and-re-embedding)).

## Sync documents from GitHub

GitHub has two connection strategies, like Drive. Knowledge Hub uses **user OAuth**. The CLI uses a **personal access token** from the environment only (never persisted). Do not paste a token into the browser.

### Knowledge Hub (user OAuth)

1. Create a GitHub OAuth App (or GitHub App with user-to-server OAuth) with
   callback on the **Hub** origin:
   `http://localhost:3000/api/v1/connectors/github/oauth/callback`
   (or your deployed Hub URL). The Hub BFF forwards the session cookie; do not
   point the provider at `:8000` directly. Re-register the URI after changes.
2. Set `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`,
   `GITHUB_OAUTH_REDIRECT_URI`, and optionally `GITHUB_OAUTH_FRONTEND_REDIRECT`
   (see [`.env.example`](.env.example)). Never commit those values.
3. Install the extra: `uv sync --extra github`.
4. In Knowledge Hub, click **Connect**. GitHub owns consent. After the callback,
   choose a **repository** (and optionally a ProjectV2) in the picker, then
   **Save and sync**. **Change selection** updates the scope later.
   **Disconnect** revokes the stored grant.
5. Optional env `GITHUB_OWNER` / `GITHUB_REPO` (and Project fields) only
   pre-seed the grant after Connect; Hub selection replaces them. CLI still
   uses those env vars with a PAT.
6. Grant files live under `data/github-oauth-*.json` (gitignored, mode `0600`).
   The browser never sees tokens.

Least-privilege scopes: repository contents read, plus Project/Issues read when
ProjectV2 sync is enabled. Classic OAuth `repo` consent is account-wide; Kernector
only syncs the repository (and optional project) saved in Hub selection.

### CLI (PAT)

1. Create a fine-grained PAT (or classic token) with contents read (and project
   read if using ProjectV2 Issues).
2. Set `GITHUB_TOKEN`, `GITHUB_OWNER`, `GITHUB_REPO`, and optional filters
   (see [`.env.example`](.env.example)).
3. Install and run:

```bash
uv sync --extra github
uv run python -m presentation.cli.sync_github
```

Exit codes match Drive (`0` / `1` / `2`). The CLI prints
`discovered` / `ingested` / `updated` / `skipped` / `removed` / `failed`.
`discovered` excludes removals. Sync **reconciles** disappeared GitHub
`source_type=github` rows (vectors then catalog) only on a fully successful
listing with zero per-document failures. Incomplete pagination or rate limits
abort without deletions.

Repo files use stable ids `{owner}/{repo}:{path}`, blob SHA as revision, and a
commit-pinned citation URL. ProjectV2 linked Issues (not PRs/discussions) use
the Issue node id and `updatedAt` as revision.

## Sync issues from Jira

Jira Cloud connects through Knowledge Hub with **Atlassian OAuth 2.0 (3LO)**.
There is no CLI or API-token path. Tokens stay on the server.

### Setup

1. In the [Atlassian developer console](https://developer.atlassian.com/console/myapps/),
   create an OAuth 2.0 integration. Add the Jira API scopes `read:jira-work`,
   `read:jira-user`, and `read:me`, and set the callback URL to the **Hub** origin
   `http://localhost:3000/api/v1/connectors/jira/oauth/callback`
   (or your deployed Hub URL). The Hub BFF forwards the session cookie; do not
   point the provider at `:8000` directly. Re-register the URI after changes.
   Kernector also requests `offline_access` to get a refresh token. List every
   requested scope on the Atlassian app before connecting — Atlassian only
   allows scopes already added to the app. Existing Cloud deployments that
   predate `read:jira-user` must add that scope to the app, then **reconnect**
   Jira in each Cloud workspace so create/edit discovery can read assignable
   users; older grants do not pick up the scope until re-consent.
2. Configure the Cloud OAuth application as a System Admin under
   **Settings → Jira** (`/settings/jira`). For existing env deployments, import
   with `uv run python -m presentation.cli.migrate_env_jira_oauth` (fill-gaps
   only; never overwrites saved rows). Process env `JIRA_OAUTH_CLIENT_*` is
   **not** used for Hub start/callback/refresh after cutover — see
   [System Jira OAuth apps](docs/system-jira-oauth-apps.md). Never commit
   secrets.
3. Install the extra: `uv sync --extra jira`.
4. In Knowledge Hub, click **Connect** on the Jira card. Atlassian owns consent.

### Sites and projects

- If the grant can read exactly one Jira site, Kernector selects it. With
  several sites, the picker asks you to choose one. With none, the Hub shows
  a "no Jira Cloud site" message and stores nothing.
- Pick one or more projects, then **Save**. Save triggers a sync.
- Removing a project, switching sites, or disconnecting deletes the matching
  synced issues after a danger confirmation.
- One Jira connection per workspace. Multi-instance connectors are tracked in
  [#270](https://github.com/mahmoudazaid/Kernector/issues/270).

### What syncs

Each issue becomes one Markdown document with its summary, description,
status, type, priority, labels, assignee, reporter, components, fix versions,
parent, and created time. The `updated` timestamp is the revision, not part of
the text, so a touch without content changes is not re-embedded. Comments are included only when
`JIRA_INCLUDE_COMMENTS=true`. Source ids are `{cloudId}/{PROJECT}:{KEY}`, the
revision is the issue's `updated` timestamp, and citations link to
`https://<site>/browse/<KEY>`.

Sync reconciles removed issues on a fully successful listing. It aborts
without writes when pagination repeats a `nextPageToken` or the selection
exceeds `JIRA_MAX_ISSUES` (default 5000). Page size is `JIRA_PAGE_SIZE`
(1–100, default 100). Sync is manual; there are no webhooks.

### Tokens and disconnect

Atlassian rotates refresh tokens. Kernector persists the new access and
refresh tokens together before retrying, and never reuses a consumed refresh
token. A rejected refresh marks the connection **Reconnect required** and
clears stored tokens. Atlassian has no public revoke endpoint, so
**Disconnect** deletes the local grant and synced issues only; remove the app
under your Atlassian account's connected apps to revoke access there.

Grant files live under `data/jira-oauth-*.json` (gitignored, mode `0600`).

### Smoke test

Product connector routes require a signed-in session (#447). Log in once,
reuse the cookie jar, and keep `Origin` in `AUTH_TRUSTED_ORIGINS`. The caller
needs an active membership in `DOCUMENT_CATALOG_WORKSPACE_ID` (see
[Local user auth](#local-user-auth-182-and-workspace-access-446)). Prefer the
Hub origin so the same BFF path the UI uses forwards the cookie:

```bash
COOKIE_JAR=$(mktemp)
curl -s -c "$COOKIE_JAR" -b "$COOKIE_JAR" \
  -X POST http://localhost:3000/api/v1/auth/login \
  -H 'Content-Type: application/json' -H 'Origin: http://localhost:3000' \
  -d '{"username":"alice","password":"<password>"}'
curl -s -b "$COOKIE_JAR" http://localhost:3000/api/v1/connectors/jira
curl -s -b "$COOKIE_JAR" http://localhost:3000/api/v1/connectors/jira/sites
curl -s -b "$COOKIE_JAR" -X PUT http://localhost:3000/api/v1/connectors/jira/selection \
  -H 'Content-Type: application/json' -d '{"project_keys":["ENG"]}'
curl -s -b "$COOKIE_JAR" -X POST http://localhost:3000/api/v1/connectors/jira/sync
```

Errors are typed: 422 for invalid input, 409 when the connection needs
Connect, a site, projects, or reauthorization, and 502 when Atlassian fails.

### Jira Data Center / Server (self-hosted)

Self-hosted Jira (Data Center or Server **8.14+**) connects with a
**Personal Access Token** instead of OAuth. The token stays in the server
environment: it is never written to disk, logged, stored in document
metadata, or returned to the browser.

1. In Jira, create a Personal Access Token for an account that can **browse**
   the projects you want to sync. Read access is enough; the connector only
   reads projects, issues, and comments.
2. Prefer Hub workspace configuration: a Workspace Admin saves an **HTTPS**
   Data Center base URL under the Jira card, then connects with OAuth or a
   Personal Access Token. For Hub OAuth, configure the Data Center OAuth
   application under **Settings → Jira** (`/settings/jira`), or migrate from
   env with `uv run python -m presentation.cli.migrate_env_jira_oauth` (see
   [System Jira OAuth apps](docs/system-jira-oauth-apps.md)). Product paths
   reject `http://` URLs; `JIRA_DC_ALLOW_HTTP` does **not** bypass Hub, Test
   Design, MCP, or Xray. Never commit Personal Access Tokens.
3. The API host must reach the Jira server directly (for example over your
   VPN). Kernector calls `/rest/api/2`; there is no Atlassian cloud relay.
4. Install the extra (`uv sync --extra jira`) and restart the API.

Cloud and Data Center are **mutually exclusive** per workspace (Hub edition).
Shared settings (`JIRA_PAGE_SIZE`, `JIRA_MAX_ISSUES`, `JIRA_INCLUDE_COMMENTS`)
apply to both editions. Before switching an existing workspace from Cloud to
Data Center, **Disconnect** Jira Cloud in the Hub first so its synced issues
are removed; leftover Cloud documents are not purged automatically.
<!-- BEGIN_HEADLESS_JIRA_ENV -->
Process env remains v1-exclusive for headless/local and migrate CLI input:
setting `JIRA_DC_BASE_URL` / `JIRA_DC_TOKEN` together with
`JIRA_OAUTH_CLIENT_ID` / `JIRA_OAUTH_CLIENT_SECRET` fails at startup (and in
the migrate CLI), so migrate Cloud and Data Center apps in **separate** CLI
runs. See [`.env.example`](.env.example) headless markers.
<!-- END_HEADLESS_JIRA_ENV -->

In Data Center mode the Hub card has no Cloud site step: **Browse** lists
projects visible to the Hub vault credential, and Save triggers a sync.
`/sites` and `/site` return `409 jira_data_center_mode` when the workspace
edition is Data Center (Hub OAuth start/callback still run the Data Center
OAuth flow). A missing Hub base URL returns `409 jira_setup_required`. With
no Hub credential, Browse and Save return `409 jira_reauthorization_required`.
A rejected credential shows **Token rejected** and returns
`409 jira_reauthorization_required`; reconnect from the Hub, and the next
successful request clears the state.

Issue descriptions and comments use Jira wiki markup, converted to Markdown
(headings, lists, tables, code and noformat blocks, links, mentions, bold and
italic). Source ids are `{serverId}/{PROJECT}:{KEY}`; when the server reports
no `serverId`, a stable hash of the base URL is used. If the server identity
changes, the next selection or sync purges this connector's documents and
asks you to choose projects again.

Jira administrators may cap search page size below `JIRA_PAGE_SIZE`
(`jira.search.views.default.max`). The connector advances by the number of
issues actually returned, and aborts without writes if the reported `total`
changes mid-sync. **Remove** clears the saved Hub selection and synced issues
but leaves the Hub vault credential until you Disconnect; revoke the token in
Jira to cut access.

#### Jira issues as a Test Design source (#353 / #423 / #568)

With `DOMAIN_TOOL_PACKS=software-delivery`, Test Design plans coverage from one
live Jira issue (provider `jira`). Cloud vs Data Center is chosen from the
**workspace Hub edition** (SQL row + Hub vault credential), not from process
Data Center env. <!-- BEGIN_HEADLESS_JIRA_ENV -->Env `JIRA_DC_BASE_URL` /
`JIRA_DC_TOKEN` and the JSON state at `JIRA_DC_STATE_PATH` are **not** used
for Test Design routing or auth.<!-- END_HEADLESS_JIRA_ENV -->

| Workspace Hub setup | Test Design `jira` provider |
| --- | --- |
| Edition unset | Unregistered → `409 jira_edition_not_selected` |
| `data_center` without a Hub base URL | Unregistered → `409 jira_setup_required` |
| `data_center` with Hub URL + Hub OAuth/PAT | Registered; fetch uses the Hub vault bearer |
| `cloud` with process Cloud OAuth app ready | Registered for the workspace Cloud grant |
| `cloud` without Cloud OAuth app on the server | Unregistered → `409 jira_setup_required` |

**Upgrade from env-only DC:** selecting edition / connecting in the Hub does
not copy a process env token into the vault. Before Test Design Jira works
after upgrade, an admin must (1) set the workspace edition, (2) for Data
Center save the base URL, and (3) Connect with Hub OAuth or a PAT. Until then,
`provider: "jira"` fails closed as above.

Xray **export** (HTTP and MCP) uses the trusted caller workspace Hub Jira
config
([#569](https://github.com/mahmoudazaid/Kernector/issues/569)). Google Drive
export stays process-bound (operator workspace + env grants). Draft create/read
and Jira/GitHub source fetch use the trusted caller workspace.

Accepted locators (Data Center Hub URL or Cloud saved site, as registered):

- An issue key such as `ENG-7` (case-insensitive, surrounding spaces ignored).
- A browse URL on the Hub-configured host / saved Cloud site
  (`…/browse/ENG-7`). Scheme, host, port, and context path must match exactly;
  queries, fragments, credentials, and extra path segments are rejected.

In chat, browse URLs on the configured host/site are always recognized. Bare
keys are recognized only for projects in the saved Hub selection, and only when
written in uppercase. A message that names more than one issue is ambiguous.
Chat Test Design routing follows the asker's workspace Hub config. On MCP,
call `test_design_start` with `provider: "jira"` and the key or browse URL as
`locator` (MCP resolves Jira through the authenticated caller's workspace Hub
config; [#569](https://github.com/mahmoudazaid/Kernector/issues/569)). The
deprecated `issue_locator` argument accepts GitHub Issues only.

Evidence is the issue summary, description, and (optionally) an
acceptance-criteria text field, converted to Markdown. For Data Center set
`JIRA_DC_ACCEPTANCE_CRITERIA_FIELD` (parsed even when env `JIRA_DC_*` mode is
off, so Hub-routed DC / Cloud XOR-safe deployments still include it); for Cloud
set `JIRA_ACCEPTANCE_CRITERIA_FIELD` (`customfield_<digits>`). Non-text values
are ignored. An issue with neither description nor acceptance criteria has
insufficient evidence. Cloud ADF/plain descriptions are capped at 10,000
characters (coverage-planning truncation marker). The issue `updated` time
alone does not invalidate a confirmed draft; changes to the evidence text do.
Responses and logs omit tokens, cloud ids, and raw Jira payloads.

## Incremental sync and re-embedding

Connector sync fingerprints each READY document so unchanged text is not
re-embedded ([ADR 0012](docs/adr/0012-document-identity-fingerprints-sync-state.md)).
Each catalog row stores the extracted-text fingerprint, the source-metadata
fingerprint, the processing profile (chunker version, `CHUNK_SIZE`,
`CHUNK_OVERLAP`, `OPENROUTER_EMBEDDING_MODEL`), and the provider content hash
when the provider has one (Drive `md5Checksum`, GitHub blob SHA).

For a READY row, sync decides in this order:

| Situation | Fetch | Embed | Outcome |
| --- | --- | --- | --- |
| Stored profile differs from the current one | yes | yes | `updated` |
| Same revision | no | no | `skipped` |
| Both provider hashes present and equal, connector can rebuild metadata, content format unchanged | no | no | `metadata_updated` |
| Fetched text and content format unchanged, metadata unchanged | yes | no | `metadata_updated` |
| Fetched text and content format unchanged, metadata changed | yes | no (chunk metadata rewritten in place) | `metadata_updated` |
| Fetched text changed, content format changed (for example `.txt` renamed to `.md`), or no stored text fingerprint | yes | yes | `updated` |

A metadata rewrite that finds no chunks, or a chunk count different from the
catalog row, falls back to a full re-ingest. A vector-store or BM25 failure
fails that document without advancing the catalog, so the next sync retries it.

**Legacy rows.** Rows written before fingerprints existed have no stored
profile. They count as unknown, not as a mismatch: an unchanged revision is
skipped and adopts the current profile (logged as
`processing_profile_adopted`); a changed revision is fetched and re-ingested.

**Changing `CHUNK_SIZE` or `CHUNK_OVERLAP`.** The next sync re-ingests every
READY row whose stored profile is known and different. Uploaded documents are
re-chunked when they are next replaced.

### Workspace-scoped Chroma layout (#448)

Vector and BM25 indexes are bound per trusted `workspace_id`, not by project
filters. Under `CHROMA_PERSIST_PATH` (default `data/chroma`), each workspace
uses a case-safe subdirectory (UTF-8 hex of the exact id) with the configured
`CHROMA_COLLECTION` name. BM25 hydrates only from that workspace’s collection.

**Migrate a legacy single-root Chroma tree** before the upgraded API/MCP/sync
processes first open Chroma (#448 / #574). Self-hosted Compose runs this in the
`migrate` oneshot (`python -m presentation.cli.migrate`) before `api`/`mcp`
start. For non-Compose installs, use the runbook below.

`--owner` must equal `DOCUMENT_CATALOG_WORKSPACE_ID`. Stop API, MCP, and sync
CLIs first so they cannot create `<CHROMA_PERSIST_PATH>/<hex(owner)>` before
migrate runs. Never blind-delete a nonempty workspace directory.

```bash
# 1. Dry-run — non-mutating per-source diagnostic (no vector/catalog/marker writes)
uv run python -m presentation.cli.migrate_chroma_workspace \
  --owner "$DOCUMENT_CATALOG_WORKSPACE_ID" --dry-run
```

Diagnostic fields operators can grep: `source_id`, `action`, `reason`,
`catalog_status`, `catalog_chunk_count`, `workspace_vector_count`,
`legacy_vector_count`, `degraded_source_ids`. Actions include
`copy_missing`, `already_healthy`, `already_degraded`, `degrade_collision`,
`degrade_missing_legacy`, `degrade_incompatible_profile`, and
`degrade_unproven_ownership_or_profile`.

```bash
# 2. Backup catalog SQLite + CHROMA_PERSIST_PATH (legacy root and any
#    workspace dirs) before mutating.
# 3. Execute — whole-source merge of proven legacy chunks into the workspace
uv run python -m presentation.cli.migrate_chroma_workspace \
  --owner "$DOCUMENT_CATALOG_WORKSPACE_ID"
```

Execute prints the same diagnostic shape afterward (actual actions taken +
`degraded_source_ids`). Exit non-zero only for hard failures (ownership
verification, store I/O), not for per-source `DEGRADED`. Merge requires
positive proof per source: catalog ownership matches `--owner`. Annotated
legacy chunks must carry an `embedding_profile` matching the workspace System
AI embedding identity (including equivalent null-vs-default `base_url`
fingerprints). True-legacy chunks (missing `embedding_profile`) may
`copy_missing` only when catalog `processing_fingerprint` is present and
compatible with that System AI profile; a missing or mismatched fingerprint
marks `degrade_incompatible_profile` (NULL fingerprints are incompatible,
matching runtime READY checks). Mixed annotated + profile-less rows,
collisions on incomplete workspaces (same chunk id, different `chunk_sha256`
/ profile when a copy is still needed), or incomplete legacy sets mark that
source `DEGRADED` without partial copy; other sources continue. A complete
READY workspace that already matches catalog cardinality stays
`already_healthy` even when a stale legacy copy overlaps the same chunk ids.
Catalog rows that are already `DEGRADED` report `already_degraded` (no further
merge write). The layout marker is written only after every in-scope source is
recovered, already-healthy, `already_degraded`, or explicitly `DEGRADED`.
System AI embedding defaults are resolved only when READY rows need profile /
fingerprint proof. Layout stage→publish still seals the marker when System AI
is not configured yet (Compose can start `api`/`mcp` so defaults can be set);
READY sources that cannot be proven in that case become `DEGRADED` and need
reindex after System AI is configured.

```bash
# 4. Verify — re-run dry-run; expect already_healthy / already_degraded /
#    degrade_* only (no pending copy_missing). Confirm workspace vector
#    counts and the degraded_source_ids list match the execute output.
uv run python -m presentation.cli.migrate_chroma_workspace \
  --owner "$DOCUMENT_CATALOG_WORKSPACE_ID" --dry-run
```

**`DEGRADED` sources.** Re-sync the connector or re-upload the document so
ingest republishes workspace vectors; do not treat migrate as finished for
those rows. Scoped reads (chunks / retrieve / Chat / Test Design / MCP)
fail closed with `vector_store_out_of_sync` (HTTP 409) when a READY source
with `chunk_count > 0` is missing or mismatched in the workspace store.

**Rollback.** Restore the backed-up catalog SQLite and `CHROMA_PERSIST_PATH`
tree, then restart services. The legacy root is left in place until you
archive it separately after a successful migrate. If ownership cannot be
verified, do not migrate—rebuild that workspace only (empty its Chroma dir,
clear its READY catalog rows, re-sync / re-upload).

GitHub OAuth/sync/purge is workspace-scoped
([#449](https://github.com/mahmoudazaid/Kernector/issues/449)). Jira Cloud
OAuth/sync/purge is workspace-scoped
([#451](https://github.com/mahmoudazaid/Kernector/issues/451)). Jira Data
Center Hub connect/sync is workspace-scoped
([#452](https://github.com/mahmoudazaid/Kernector/issues/452) /
[#567](https://github.com/mahmoudazaid/Kernector/issues/567)); Test Design Jira
routing uses that Hub edition/vault
([#568](https://github.com/mahmoudazaid/Kernector/issues/568)). MCP, Xray, and
`configured_connectors` also use that Hub edition/vault
([#569](https://github.com/mahmoudazaid/Kernector/issues/569)). Process
`JIRA_DC_*` / JSON state remain only for explicit headless/local #346
composition. Drive connector paths remain env-bound until a per-workspace
grant store ships.

### Changing the embedding model

Replacing documents one by one is not a supported way to switch embedding
models. A different vector size breaks both upsert and query against the
existing collection, and the same size would mix two vector spaces. Rebuild
instead:

1. Stop the API, MCP server, and any sync CLI.
2. Remove the workspace directory under `CHROMA_PERSIST_PATH` (or point
   `CHROMA_COLLECTION` at a new collection name inside that workspace dir).
3. Clear the workspace's catalog rows. Until dedicated tooling lands
   ([#201](https://github.com/mahmoudazaid/Kernector/issues/201)), back up the
   SQLite file and run
   `sqlite3 data/catalog/catalog.sqlite "DELETE FROM catalog_documents WHERE workspace_id = '<workspace_id>';"`.
   Without this step, legacy rows are skipped and never reach the new
   collection.
4. Set `OPENROUTER_EMBEDDING_MODEL`, start the app, re-run every connector
   sync, and re-upload uploaded documents.
5. Delete the old collection once the new one is verified.

## Projects and source associations

A project groups the sources that describe one product (#372). Create it, then
associate connector scopes with it. Projects live in the catalog database for
`DOCUMENT_CATALOG_WORKSPACE_ID`.

Project HTTP requires a signed-in membership-backed caller (#447). Provision a
user, grant workspace access (membership only is fine on an empty catalog —
`create` then self-grants the new project), log in through the Hub BFF, and
reuse the cookie jar:

```bash
uv run python -m presentation.cli.create_user --username alice
uv run python -m presentation.cli.grant_workspace_access \
  --username alice --all-existing-projects

COOKIE_JAR=$(mktemp)
curl -s -c "$COOKIE_JAR" -b "$COOKIE_JAR" \
  -X POST http://localhost:3000/api/v1/auth/login \
  -H 'Content-Type: application/json' -H 'Origin: http://localhost:3000' \
  -d '{"username":"alice","password":"<password>"}'
curl -s -b "$COOKIE_JAR" -X POST http://localhost:3000/api/v1/projects \
  -H 'Content-Type: application/json' -d '{"name":"Order Intake","slug":"proj"}'
curl -s -b "$COOKIE_JAR" -X POST http://localhost:3000/api/v1/projects/<project_id>/sources \
  -H 'Content-Type: application/json' \
  -d '{"connector_id":"<id>","scope_kind":"repo","scope_value":"acme/proj-orders","roles":["backend","api_contract"]}'
curl -s -b "$COOKIE_JAR" http://localhost:3000/api/v1/projects/<project_id>
```

- Scopes: GitHub `repo` = `owner/name`; Jira `project_key` = `PROJ`. Google
  Drive files and GitHub ProjectV2 issues have no scope yet and cannot be
  associated.
- Roles must be contexts registered by an enabled pack
  (`DOMAIN_TOOL_PACKS=software-delivery`: `business`, `api_contract`,
  `frontend`, `backend`, `operations`, `testing`, `documentation`). Without a
  pack, roles must be empty.
- A scope already confirmed in other projects needs
  `"acknowledged_shared_with": ["<their project_id>", …]`; otherwise the
  request fails with `409 shared_scope_confirmation_required` listing them.
- Confirm (`POST …/sources/confirm`) and remove (`DELETE …/sources?…`) need the
  association's current `expected_version`; a stale one returns
  `409 project_version_conflict`.
- Each GitHub repository becomes a default component. The project detail
  lists components and the structural `context_coverage`
  (`associated` / `not_associated` per registered context).
- Kernector does not suggest associations yet: no connector supplies
  authoritative link evidence.

MCP clients can list projects with the read-only `core.project_list` tool when
it is on the calling profile's allowlist (Admin UI `/settings/mcp` or
`PUT /api/v1/admin/mcp/profiles/{id}/allowlist`).

## Logging and monitoring

Kernector emits structured stdlib logging for ask, rewrite/retrieve, ingest, and
tool invocation. Set the process log level with `LOG_LEVEL` (default `INFO`):

```bash
LOG_LEVEL=DEBUG HTTP_DEV_CORS=true uv run uvicorn presentation.http.app:app --reload
```

`load_runtime_settings()` applies this at composition bootstrap.

### Correlation lifecycle

Every chat path from `build_tool_augmented_ask` is wrapped in `CorrelatedAsk`,
including when no Software Delivery pack is enabled. On each
`GroundedAsk.execute` turn:

1. Bind a `request_id` (UUID hex) via a `ContextVar`, or **reuse** an id already
   bound by an outer caller.
2. Nested ask / rewrite-retrieve / invoke-tool logs read that same id.
3. Restore the previous ContextVar binding with `reset(token)` in a `finally`
   block — never force-clear a caller’s outer context.

### Log format

Each operation emits **one single-line JSON object** (sorted keys), for example:

```json
{"hit_count":1,"latency_ms":12,"model":"test-model","operation":"ask","outcome":"success","request_id":"…","source_type":"knowledge_document","total_tokens":99}
```

Typical fields when available:

- `operation` / `outcome` (`ask`, `rewrite_retrieve`, `invoke_tool`, `ingest`, `ask_turn`)
- `outcome` values: `success`, `insufficient`, `error`, or `delegated` (router
  handed off to grounded ask; the nested `ask` event is terminal)
- `request_id`, `path` (`rag` | `tools` | `task_prompt`)
- `pack` (`software-delivery` on tool routes)
- `tool`, `prompt_key`, `source_type`
- `hit_count` / `chunk_count` / `source_count`
- `latency_ms`, `model`, token usage ints from `RunMeta`

String field values are normalized (control characters / newlines replaced) so
one call cannot forge additional log lines or alternate `operation` events.

**Do not expect logs to contain:** document or chunk text, prompts, secrets or
API keys, raw provider bodies, tool arguments/results, or exception *messages*
(only exception type names). Structured error fields:

- `error_type` — sanitized category when the operation maps failures that way
  (for example `judge_error` / `observation_integrity` on `judge_observe`), or
  the exception type name when no category is recorded
- `exception_type` — optional exception type name when `error_type` holds a
  category (for example `"ProviderError"`) so logs stay correlatable with reports

Workspace/tenant correlation is deferred until an authorized identity exists;
storage details such as the Chroma collection name are not logged as a
workspace id.

### Run details in Next.js chat

Each completed Ask turn (success, insufficient evidence, or operational failure)
can show collapsed **Run details**. Metadata reaches the UI only through typed
`RunMeta` on `AskResponse.run` (and the chat turn mapping) — never by parsing
log files.

When present, Run details may show:

- request ID
- outcome (`success` / `insufficient` / `error`)
- latency
- model
- token usage
- pack
- query rewritten (`yes` / `no`) — flag only, never the query text
- retrieval hit count
- citation count (one entry per citation attached to the response; same as hit count today because citations are built 1:1 from hits without deduplication)
- invoked tool **names**

Unset optional fields are omitted. The UI does **not** display prompts, queries,
retrieved chunks, document content, tool arguments/results, secrets, raw
provider responses, generation settings blobs, or exception text (including
`error_type`).

The diagrams document implemented layering and the current ingest path. Extending
Kernector means enabling packs behind composition’s allowlist, or adding adapters
that emit `SourceDocument`, without widening the shared domain with
product-specific entities.
