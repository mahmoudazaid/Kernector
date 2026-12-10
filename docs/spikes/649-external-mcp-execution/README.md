# Spike #649 — External MCP execution and delegation

Research-only spike: capability matrices, trust/handoff contracts, ADR 0018,
and an IDE-agnostic PoC. **No** production #655 tools or `McpToolRegistry`
registrations.

## Quick start

```bash
uv run pytest test/spikes/649_external_mcp/ -q
uv run python docs/spikes/649-external-mcp-execution/poc/run_poc.py
```

## Layout

| Path | Purpose |
| --- | --- |
| `registry-inventory.md` | Existing Kernector registries review |
| `registry-framework.md` | External capability catalog framework |
| `operation-requirements.md` | Per-operation requirements |
| `capability-matrix.md` | Cloud vs DC vs ADO ops matrix |
| `field-metadata-matrix.md` | Field-level availability |
| `fallback-strategy.md` | Trust / fallback rules |
| `guarantee-matrix.md` | Dup prevention guarantee split |
| `live-probe-notes.md` | Live probe policy + this-env result |
| `verification-procedure.md` | Client-agnostic first-use / revalidation procedure |
| `downstream-deltas.md` | Proposed #648/#650–#655 AC deltas |
| `follow-up-tickets.md` | Production infra follow-ups (no duplicate tickets) |
| `coverage.md` | AC coverage + RQs |
| `fixtures/` | Offline tools/list fixtures |
| `poc/run_poc.py` | Scripted multi-tool PoC (simulated vs fixture vs live) |
| `spikes/external_mcp_649/` | Spike-local Python package |
| `test/spikes/649_external_mcp/` | Contract tests |
| `docs/adr/0018-*.md` | Architecture decision |

## ADR

[ADR 0018 — Client-mediated work-item execution and external MCP capability verification](../../adr/0018-client-mediated-work-item-execution.md)
