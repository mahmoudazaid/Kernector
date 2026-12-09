# Registry inventory (#649)

Review of existing Kernector registries **before** proposing an external MCP
capability catalog. Governing rule: [ADR 0017](../../adr/0017-architecture-governance-and-extension-standards.md)
§3–4 — reuse seams; do not invent a production parallel mega-registry in this spike.

| Existing seam | Path | Role | Fit for external tracker MCP? |
| --- | --- | --- | --- |
| Hub `ToolRegistry` | `application/invoke_tool.py` | Kernector `domain.ports.Tool` dispatch | **No** — Kernector-owned tools only |
| Pack `build_tools` / `build_mcp_tools` | `packs/software_delivery/registration.py` | Pack Hub + MCP contributions | **No** — Kernector-exposed surface; external Jira MCP stays client-side |
| `McpToolRegistry` | `composition/mcp/tool_registry.py` | Allowlisted Kernector MCP tools; HITL (ADR 0010) | **Reuse patterns** (allowlist ≠ approval, fail-closed). **Do not** register external tracker tools here |
| MCP wiring allowlist | `composition/mcp/wiring.py` | Pack MCP entrypoints | Kernector presentation only |
| Provider `CapabilityStatus` | `domain/providers/model_capabilities.py` | `verified` / `unverified` for AI models | **Reuse vocabulary/tiers** (ADR 0017 §5); different domain |
| Work-item create contracts (#648) | Documented in `ARCHITECTURE.md`; models on feat/648 branch (`application/work_items/create_*.py`) | Create metadata provenance + outcomes | **Reuse** for create-path trust/outcome semantics; not a general external-tool catalog |
| #410 discovery | `ARCHITECTURE.md` work-item config section; composition work_item_config | Native Jira create-meta | Optional native supplement; DC MCP gaps already noted |

## Decision (spike)

- **Do not** extend production `McpToolRegistry` or `ToolRegistry` to hold
  external MCP servers.
- Ship a **spike-local** `ExternalCapabilityCatalog` under
  `spikes/external_mcp_649/` with fixtures and harness tests.
- ADR 0018 adopts the **contract**. Production persistence/API is deferred to
  follow-up tickets if #655-embedded curated mappings prove insufficient
  (`follow-up-tickets.md`, RQ-9).
