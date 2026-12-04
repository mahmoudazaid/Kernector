# Kernector web (Next.js)

App Router shell for the future presentation layer. Talks to Kernector only over HTTP (see [ADR 0002](../docs/adr/0002-nextjs-presentation-migration.md)). Typed client types are generated from the Python OpenAPI contract (#127). Auth and feature pages are out of scope here.

## Requirements

- Node.js **22+** (`web/.nvmrc`)
- npm (lockfile committed; use `npm ci`)
- `uv` (repo root) for OpenAPI export / contract-drift check

## Setup

```bash
cd web
npm ci
```

Copy `.env.example` to `.env.local` if you need to override public vars. Only `NEXT_PUBLIC_*` values are browser-exposed; server-only secrets (for example `ADMIN_API_TOKEN` for the MCP Access BFF) must never use that prefix. `next.config` also loads the repo-root `.env` so local dual-stack can share `ADMIN_API_TOKEN` with FastAPI.

`NEXT_PUBLIC_API_BASE_URL` defaults to `http://127.0.0.1:8000` (browser-visible). Trailing slashes are stripped.

> **Deploying:** `NEXT_PUBLIC_*` values are inlined at **build** time, not read at runtime. A production build with this unset ships the localhost default to every browser. Set it in the build environment before `npm run build` — rebuilding is the only way to repoint an image at a different API host.

### Local API + CORS

Chat and Settings call the FastAPI origin from the browser. Enable CORS for the Next origin:

```bash
# repo root
HTTP_DEV_CORS=true uv run uvicorn presentation.http.app:app --reload

# web/
npm run dev   # origin must be http://localhost:3000 (matches HTTP_CORS_ORIGINS default)
```

## Scripts

| Command                | Purpose                                                                |
| ---------------------- | ---------------------------------------------------------------------- |
| `npm run dev`          | Local App Router server (Turbopack)                                    |
| `npm run build`        | Production build                                                       |
| `npm start`            | Serve the production build                                             |
| `npm run lint`         | ESLint                                                                 |
| `npm run typecheck`    | TypeScript (`tsc --noEmit`)                                            |
| `npm test`             | Vitest unit/component tests                                            |
| `npm run format`       | Prettier write                                                         |
| `npm run format:check` | Prettier check                                                         |
| `npm run api:export`   | Write `openapi/openapi.json` from FastAPI                              |
| `npm run api:generate` | Export OpenAPI + regenerate `lib/api/generated/schema.d.ts`            |
| `npm run api:check`    | Fail if committed OpenAPI/client artifacts are stale (PR CI on `main`) |

## Routes

Placeholder destinations (no invented product behavior):

- `/` — Dashboard
- `/documents` — Knowledge Hub
- `/chat` — Chat
- `/settings` — Settings

Global UI states: `loading.tsx`, `error.tsx`, `global-error.tsx` (root layout failures), `not-found.tsx`, plus reusable empty/unavailable components under `components/states/`.

## Visual direction

**Instrument panel** — a cool, professional AI knowledge workspace identity (not a wireframe, not a marketing landing page). Full decision record: [ADR 0003](../docs/adr/0003-nextjs-instrument-panel-visual-identity.md).

| Token role         | Choice                                                                                                                                                                            |
| ------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Neutrals           | Cool slate surfaces (`--kern-bg` / `--kern-surface` / `--kern-surface-2`)                                                                                                         |
| Accent             | Restrained teal (`--kern-accent`, `--kern-accent-soft`) for active nav, brand mark, and status cues                                                                               |
| Focus              | Matching teal outline (`--kern-focus`) — never rely on color alone                                                                                                                |
| Type               | IBM Plex Sans + IBM Plex Mono with `--kern-text-xs`…`--kern-text-xl`; self-hosted complete IBM files in `app/fonts` (Latin, Latin Extended, Cyrillic, Greek for Sans, Vietnamese) |
| Radius / elevation | 6–8px radii; soft `--kern-shadow-1` / `--kern-shadow-2`; controls use `--kern-radius-pill`                                                                                        |
| Controls           | Soft glass emboss; checked checkboxes show a white ✓ on teal accent fill                                                                                                          |
| Motion             | `--kern-duration` + `--kern-ease`; emphasis uses `--kern-duration-emphasis` + `--kern-ease-out`. Dialogs: independent overlay fade + spring panel scale (`DialogFrame`)           |

Semantic tokens live in `styles/tokens.css` and are consumed by `app/globals.css`. Light and dark themes are designed as paired surfaces (not a flat invert). Keep the shell domain-neutral; pack-specific branding stays gated. Apply the emboss recipe on every product surface (shell, chat, settings, Knowledge Hub, Test Design); do not ship native or flat controls that diverge from ADR 0003. Checked checkboxes must show a white check mark on the teal accent face (Settings / Test Design recipe) — not an empty filled square or OS-native glyph. Workspace pages (Knowledge Hub, Chat, Dashboard, Test Design) fill `.kern-main` width; Settings may keep a narrow form column. Product dialogs use `DialogFrame` (independent overlay fade + spring panel scale). Confirms use `ConfirmDialog` — never `window.confirm` / `alert` / `prompt`. Knowledge Hub connectors reuse the Drive card (Account \| Indexed, Last synced, Browse / Sync / Disconnect) and open scope selection in a `kern-picker-dialog` browse overlay — never an inline form on the card. GitHub uses a two-panel **Choose GitHub sources** dialog (repository + optional Project). On Save, dismiss the picker immediately and show the card busy overlay until sync finishes (ADR 0003 §12). Screen-level waits use `Loader` / `LoadingState` (blinking brand mark) centered in `.kern-main` via `aria-busy` + `.kern-content-state` — never a heading + loader column, “Loading …” lead copy, skeleton bars, or a second spinner from `app/loading.tsx`. Visible timestamps use `formatTimestamp` (`09 Sep 2026, 09:35 AM`) — never relative “ago” copy or locale-default `toLocaleString()`.

**Logo and app icons** — all brand files live in `public/brand/` (not under `app/`). Colors follow Instrument panel tokens (`--kern-accent` `#0f766e`, `--kern-accent` dark `#2dd4bf`, `--kern-bg` / `--kern-surface` / `--kern-ink`). Replace files there to rebrand.

| File                             | Use                                                                           |
| -------------------------------- | ----------------------------------------------------------------------------- |
| `kernector-mark.png` (+ `.webp`) | Raster mark for icons / OG; the shell uses a token-colored SVG                |
| `kernector-thinking.svg`         | Standalone thinking mark (chat uses the inline component + “Thinking…” label) |
| `kernector-tab.png`              | Browser tab / shortcut icon (light slate)                                     |
| `favicon.ico`                    | `/favicon.ico` (rewritten from this file)                                     |
| `apple-touch-icon.png`           | Home-screen / Apple icon                                                      |
| `opengraph.png`                  | Open Graph / social image                                                     |

`app/layout.tsx` `metadata.icons` and `openGraph.images` point at these URLs. Do not add `app/favicon.ico` / `app/icon.png` — those Next file conventions split assets and reintroduced the default triangle. Hard-refresh the tab if a cached icon remains.

## Responsive shell

The compact-shell breakpoint is **680px** (`max-width` in `app/globals.css`). Below that width the sidebar collapses behind the header menu button. The value is kept as a literal media-query threshold (CSS custom properties are not portable across `@media` queries here).
