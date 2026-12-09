# Live probe notes (#649)

## Policy

- Prefer authorized Jira Cloud and Data Center MCP probes when credentials and
  project permissions exist.
- Rate-limit probes; stay project-scoped; never log tokens or Authorization
  headers.
- Sanitize all artifacts with `spikes.external_mcp_649.sanitizer` before commit.
- Env flags (default off in CI):
  - `KERNECTOR_649_LIVE_PROBE=1`
  - `KERNECTOR_649_LIVE_TOOLS_JSON=/path/to/sanitized_tools_list.json`

## Result in this spike environment

**No live Cloud or DC MCP session was available** during execution. Matrices are
filled from offline fixtures + #410 documented findings (DC create-meta gaps;
historical HTTP 429 on some DC MCP calls).

When probes become available:

1. Capture sanitized `tools/list`.
2. Register into `ExternalCapabilityCatalog`.
3. Optionally stamp `runtime_verified` or `rate_limited` / `auth_failed` via
   inventory helpers.
4. Update `capability-matrix.md` and `field-metadata-matrix.md` cells.
5. Do **not** claim `runtime_verified` where probes were blocked.
