# Live probe notes (#649)

## Policy

- Follow `verification-procedure.md` (client-agnostic; not Cursor/Claude-only).
- Prefer authorized Jira Cloud and Data Center MCP probes when the **client**
  holds credentials and project permissions. Kernector must not store them.
- Rate-limit probes; isolated test project; never log tokens or Authorization
  headers.
- Sanitize all artifacts with `spikes.external_mcp_649.sanitizer` before commit.
- Env flags (default off in CI):
  - `KERNECTOR_649_LIVE_PROBE=1`
  - `KERNECTOR_649_LIVE_TOOLS_JSON=/path/to/sanitized_tools_list.json`

## Simulated vs real

- PoC fixture observation bundles (`simulated=False` offline data) only prove
  the evaluator path. They are **not** live runtime verification.
- Matrix `runtime_verified` cells require an accepted live probe or operator
  attestation per ADR 0018 §6.

## Result in this spike environment

**No live Cloud or DC MCP session was available** during execution. Matrices are
filled from offline fixtures + #410 documented findings (DC create-meta gaps;
historical HTTP 429 on some DC MCP calls). Create rows remain
`schema_supported` for live purposes.

When probes become available:

1. Capture sanitized `tools/list`.
2. Register into `ExternalCapabilityCatalog`.
3. Authorize `capability_probe` (HITL + isolation); evaluate
   `ProbeObservationBundle`.
4. Stamp `runtime_verified` or `rate_limited` / `auth_failed` via probe helpers.
5. Update `capability-matrix.md` and `field-metadata-matrix.md` cells.
6. Do **not** claim `runtime_verified` where probes were blocked or simulated.
