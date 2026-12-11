# Live probe notes (#649)

## Policy

- Follow `verification-procedure.md` (client-agnostic; not Cursor/Claude-only).
- Use an **already authorized** external MCP client/server. Kernector must not
  store tracker credentials or require a duplicate native tracker connection.
- Rate-limit probes; isolated test project; never log tokens or Authorization
  headers.
- Sanitize all artifacts with `spikes.external_mcp_649.sanitizer` before any
  optional evidence commit under `evidence/` (never commit secrets).
- Capture helper: `poc/capture_live_mcp.py` (stdio MCP JSON-RPC).
- PoC live env (all required when `KERNECTOR_649_LIVE_PROBE=1`):
  - `KERNECTOR_649_LIVE_CAPTURE_JSON` — sanitized package with `tools/list` **and**
    `tools/call` steps (`live: true`)
  - `KERNECTOR_649_LIVE_PROJECT_REF`
  - `KERNECTOR_649_LIVE_APPROVED_BY`
  - `KERNECTOR_649_LIVE_ISOLATION_CONFIRMED=1`
- Deprecated: `KERNECTOR_649_LIVE_TOOLS_JSON` alone → **BLOCKED** (not live create
  verification).

## Simulated / offline vs real

| Mode | Counts as live runtime verification? |
| --- | --- |
| Default offline PoC + fixtures | **No** → `LIVE_STATUS=NOT_REQUESTED` |
| Offline fixture observation evaluator path | **No** |
| Live requested but prereqs missing | **No** → `LIVE_STATUS=BLOCKED`, exit **2** |
| Accepted live capture probe | **Yes** → `LIVE_STATUS=PASS` |

Matrix `runtime_verified` cells require a real `PASS` (or operator attestation
recorded in a live capture), not fixture stamps.

## Result in this spike environment

**No authorized live MCP session was configured** for CI/default runs. Offline
PoC passes with `LIVE_STATUS=NOT_REQUESTED`. Matrices remain fixture /
`schema_supported` for create until a real capture is evaluated.

When an operator runs live mode without prerequisites, the PoC now returns
`LIVE_STATUS=BLOCKED` and exit code 2 instead of reporting overall success.
