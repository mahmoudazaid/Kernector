# Registry inventory (#649)

Review of existing Kernector registries **before** proposing an external MCP
capability catalog. Governing rule: [ADR 0017](../../adr/0017-architecture-governance-and-extension-standards.md)
§3–4 — reuse seams; do not invent a production parallel mega-registry in this spike.

| Existing seam | Path | Role | Fit for external tracker MCP? |
| --- | --- | --- | --- |
| Hub `ToolRegistry` | `application/invoke_tool.py` (class); `composition/tools/registry.py` (`build_tool_registry`) | Kernector `domain.ports.Tool` dispatch for chat/`InvokeTool` | **No** — Kernector-owned tools only |
| Pack `build_tools` / `build_mcp_tools` | `packs/software_delivery/registration.py` | Pack Hub + MCP contributions | **No** — Kernector-exposed surface; external Jira MCP stays client-side |
| `McpToolRegistry` | `composition/mcp/tool_registry.py`; wired via `composition/mcp/wiring.py` | Allowlisted Kernector MCP tools; HITL ([ADR 0010](../../adr/0010-mcp-side-effect-tools-shared-registry-hitl.md)) | **Reuse patterns** (allowlist ≠ approval, fail-closed). **Do not** register external tracker tools here |
| MCP wiring allowlist | `composition/mcp/wiring.py` | Pack MCP entrypoints (`SUPPORTED_MCP_TOOL_PACKS`) | Kernector presentation only |
| Provider `CapabilityStatus` | `domain/providers/model_capabilities.py` | `verified` \| `unverified` for AI models | **Reuse vocabulary/tiers** (ADR 0017 §5); different domain |
| Work-item create contracts (#648) | `application/work_items/create_models.py`, `create_validator.py`, `create_metadata.py`, `create_native_source.py`, `create_ports.py` | Provenance `native_discovery` \| `client_supplied`; outcomes include `handed_off` / `client_reported`; verified success only via `created` + `is_verified_success` | **Reuse** for create-path trust/outcome semantics; not a general external-tool catalog |
| #410 discovery | `packs/software_delivery/README.md` (§ discovery); `composition/mcp/work_item_config.py` | Native Jira create-meta; external DC MCP historically HTTP 429; no Cloud MCP runtime dependency | Optional native supplement; DC MCP gaps already noted |

## Decision (spike)

- **Do not** extend production `McpToolRegistry` or `ToolRegistry` to hold
  external MCP servers.
- Ship a **spike-local** `ExternalCapabilityCatalog` under
  `spikes/external_mcp_649/` with fixtures and harness tests.
- ADR 0018 adopts the **contract**. Production persistence/API is deferred to
  follow-up tickets if #655-embedded curated mappings prove insufficient
  (`follow-up-tickets.md`, RQ-9).
