# External MCP Tool Capability Registry and Verification Framework (#649)

Spike-local research summary. Spike code lives under
`spikes/external_mcp_649/` (not registered in `McpToolRegistry`; not production).

## Contract

- **`ExternalToolDescriptor`** — tool_key, server identity/version, sanitized
  `tools/list`, explicit + auto mappings, schema fingerprint, revalidation due.
- **`CapabilityEvidence`** — per operation: tier (ADR 0017), verification
  status, provenance, completeness, mapping_kind, versions, failure_reason.

Partial operation support is first-class.

## Discovery

Authorized client supplies MCP `tools/list` (or offline fixture). Kernector
never opens a server-to-server session to the external MCP with user
credentials.

## Mapping

- **Automatic** — name-heuristic **candidates only** (`declared` /
  `untested`). Never `schema_supported` by itself.
- **Explicit** — required for write ops (`create_work_item`,
  `update_work_item`); mapped tool must appear in sanitized inventory.

Rejected: fully automatic production write mapping; explicit maps to missing
tools.

## Verification harness

`run_verification_harness` / `assert_second_tool_onboarding` enforce:

1. Sanitized inventory
2. Every known operation has a status row
3. Partial support accepted
4. Writes not inflated without explicit mapping
5. Fingerprint change downgrades prior runtime_verified → stale
6. Second tool (ADO fixture) onboards without API redesign

## Safe defaults

Unsupported / unknown / untested / schema_supported / rate_limited /
auth_failed / stale → draft may continue; **production create handoff requires
`runtime_verified`**. First-use / revalidation uses `authorize_capability_probe`
without prior runtime stamp. Never invent empty authoritative assignables.
Never stamp `runtime_verified` from schema, simulation, or bare client claim.
Re-register preserves stale and probe-failure evidence until inventory/version
change is revalidated.

## First-use probe (breaks create↔runtime cycle)

`first_use_probe.py`: HITL + isolated project + authorized external MCP client.
Evidence kinds: `observed_mcp_transcript`, `operator_attested` (stamp);
`untrusted_client_claim` / `simulated` (never stamp). No Kernector-owned
tracker credentials required. See `verification-procedure.md`.

## Lifecycle (ADR 0018)

Declare → Discover → Map → Validate → Verify (operation-specific probe) →
Register (catalog) → Revalidate → Deprecate. See ADR for mandatory compliance
checklist.
