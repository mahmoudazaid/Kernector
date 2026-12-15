# ADR 0018 — Client-mediated work-item execution and external MCP capability verification

- **Status:** Accepted
- **Date:** 2026-12-10
- **Drivers:** [#649](https://github.com/mahmoudazaid/Kernector/issues/649), Feature [#610](https://github.com/mahmoudazaid/Kernector/issues/610) path B, [#655](https://github.com/mahmoudazaid/Kernector/issues/655)
- **Governance:** [ADR 0017](0017-architecture-governance-and-extension-standards.md) (Accepted) — new integration pattern requires an ADR; capability tiers Declared / Schema-supported / Runtime-verified; no production parallel mega-registry without explicit follow-up

## Context

Kernector must support creating work items when the **authorized MCP client**
holds the tracker connection (Jira Cloud/DC MCP, future ADO/TFS MCP), without
Kernector storing external tracker credentials or calling the client’s MCP
server-to-server. Prior research (#410) showed DC MCP packages omit create-meta
catalog tools and some calls were rate-limited. #648 defines create payload,
metadata provenance, and outcome tags (`handed_off`, `client_reported`, …).

A naive rule — “create handoff requires `runtime_verified`, and
`runtime_verified` requires a successful create” — is circular if the only
create path is production handoff, or if verification demands a second
Kernector-native tracker connection. We need layered controls that break that
cycle without weakening RBAC, HITL, metadata validation, or duplicate prevention.

We need:

1. A **reusable, provider-agnostic** way to describe which operations an
   external MCP tool supports, with honest verification status.
2. Trust rules so client-supplied metadata and auto-mapped schemas cannot
   silently become authoritative configuration.
3. A conceptual **handoff** binding that preserves RBAC/HITL without claiming a
   client token alone prevents provider duplicates.
4. An extension lifecycle so future tools do not require repeating a full spike.
5. A **first-use capability probe** path distinct from production create
   handoff, so capabilities can become `runtime_verified` without a native
   credential duplicate.

## Decision

### 1. Integration pattern

**Supported:** Client-orchestrated mediation — Kernector issues guidance /
handoff; the authorized client calls external tracker MCP; the client may
report results back to Kernector.

**Rejected:**

- Server-to-server delegation where Kernector proxies the user’s tracker MCP
  (confused-deputy / token passthrough risk; MCP security best practices).
- Mandating a duplicate Jira (or other tracker) connection inside Kernector for
  path B or for capability verification.
- Stuffing external tracker tools into production `McpToolRegistry` /
  `ToolRegistry`.

### 2. External capability catalog (contract)

Adopt the spike-local contract in `spikes/external_mcp_649/` and
`docs/spikes/649-external-mcp-execution/`:

- `ExternalToolDescriptor` + per-operation `CapabilityEvidence`
- Discovery via client-mediated MCP `tools/list` (sanitized)
- Hybrid mapping: automatic candidates for inventory; **explicit semantic
  mapping required for write operations** before handoff guidance
- Partial operation support is first-class
- Verification harness tests pin onboarding of additional tools (ADO offline
  fixture demonstrates no framework redesign)

Production persistence of the catalog is **not** required by this ADR. #655 may
consume curated mappings + matrices. If a durable registry/API is needed later,
open a follow-up ticket (`docs/spikes/649-external-mcp-execution/follow-up-tickets.md`).
This avoids inventing a parallel mega-registry in core (ADR 0017 §4).

### 3. Capability evidence tiers and statuses

Every claim uses ADR 0017 tiers. Finer verification statuses include
`unsupported`, `unavailable`, `untested`, `auth_failed`, `rate_limited`,
`runtime_blocked`, `stale`, `unmapped`, `unknown`. Schema presence must never
be conflated with runtime success. Missing discovery must never become an empty
authoritative assignable/allowed-value list.

**Never promote to `runtime_verified` from:** schema discovery alone, simulated
execution, or an unverified client report / `untrusted_client_claim`.

### 4. Four layers (must stay separate)

| Layer | Purpose | Gate / artifact |
| --- | --- | --- |
| 1. Tool capability verification | Whether an external MCP op is trustworthy for guidance | Catalog + first-use / revalidation probe (`authorize_capability_probe`, `evaluate_probe_bundle`) |
| 2. Metadata validation | Provenance, freshness, conflicts, injection-like content | `evaluate_trust` metadata checks |
| 3. Execution authorization | Whether this request may proceed | Production: `evaluate_trust` handoff; Probe: `authorize_capability_probe` + `execution_mode=capability_probe` |
| 4. Individual execution outcome | Whether *this* create succeeded | `OutcomeRecord` (`handed_off`, `client_reported`, `created`, …) |

Capability stamps do **not** auto-verify individual outcomes. A
`runtime_verified` create capability still yields `client_reported` until that
execution is independently verified (`provider_response` / `reconciliation`).

### 5. Metadata trust boundary

External client-supplied metadata is an **untrusted claim**. Provenance,
freshness, and conflicts are tracked. Historical issues and AI recommendations
(#650) never establish authoritative configuration. Conflicts between
`native_discovery` and `client_supplied` block handoff pending human resolution.

### 6. First-use / revalidation capability probe (bootstrap)

**Problem solved:** production create handoff requires `runtime_verified`, but
obtaining that stamp must not require production handoff or a Kernector-owned
tracker connection.

**Authorized probe workflow** (`spikes/external_mcp_649/first_use_probe.py`):

1. Operation is inventory-mapped (`schema_supported` or revalidation / retry
   states). Write probes require **explicit** mapping. Prior `runtime_verified`
   is **not** required.
2. Human approval (HITL) + confirmed **isolated test project**.
3. Authorized external MCP client executes the probe; Kernector never holds
   tracker credentials.
4. Client returns a `ProbeObservationBundle` with evidence kind:
   - `observed_mcp_transcript` — sanitized multi-step MCP observations
     (writes need a successful primary tool step **and** a follow-up
     read/search that observes the claimed identifier), or
   - `operator_attested` — human confirms the tracker UI after the probe,
     with identifier + attestation note.
5. `evaluate_probe_bundle` may stamp `runtime_verified` for **that operation
   only**. Simulated bundles and `untrusted_client_claim` never stamp.
6. Probe handoffs use `execution_mode=capability_probe` and must not be treated
   as production creates for duplicate-prevention guarantees beyond single-use
   probe records.

**Operation-specific:** only the probed operation is stamped. Other ops stay
`schema_supported` / `untested` / etc. until separately verified.

**Without trustworthy evidence:** if neither transcript nor operator
attestation is available (and Kernector has no native read-back), the
capability **stays unverified**. Document that limitation; do not invent
`runtime_verified`.

**Revalidation:** on schema fingerprint, mapping, version, permission, or
destination change — mark `stale` and require a new probe. Probe entry states
include `stale`, `auth_failed`, `rate_limited`, `runtime_blocked` for retry.

**Procedure:** `docs/spikes/649-external-mcp-execution/verification-procedure.md`
(client-agnostic; not Cursor/Claude-specific). Live mode uses a sanitized
capture package (`tools/list` + `tools/call`) from an already-authorized MCP
client/server (`poc/capture_live_mcp.py` or equivalent). Offline fixtures and
schema imports are never live. If `KERNECTOR_649_LIVE_PROBE=1` but
prerequisites are missing, the PoC must report `LIVE_STATUS=BLOCKED` and exit
non-zero (not success).

### 7. Production handoff and outcomes

Handoff binds trusted workspace/user identity (ADR 0014), approved payload hash
(#651), metadata + capability snapshots, destination, expiration, execution
mode, and one-time execution identity. Consume must re-check the bound
`capability_snapshot_hash`. Kernector can enforce single-use handoff
**records**; provider-side dedupe requires client/provider cooperation
(`guarantee-matrix.md`).

**Create handoff rule:** `evaluate_trust` may set `handoff_ok=True` for
**production** create only when evidence is for operation `create_work_item`,
status `runtime_verified`, mapping `explicit`, and workspace/project/
destination / freshness / revalidation-due checks pass. `schema_supported`
alone never authorizes production create handoff (ADR 0017 §5). This gate must
**not** be used to authorize first-use probes.

Outcome tags align with intended #648 semantics: `client_reported` is never
verified success; `created` requires identifier plus trustworthy
`verification_source` (`provider_response` or `reconciliation`). Bare
`external_client_report` is insufficient for `created`.

**Gap (shipped #648):** today's `CreateOutcome` still accepts
`verification_source="external_client_report"` and treats it as verified
success. This ADR records the intended contract; closing the gap is owned by
follow-up work under **#655** — not by silently rewriting closed #648.
See `follow-up-tickets.md` and `downstream-deltas.md`.

### 8. Extension lifecycle (mandatory for future external tools)

1. Declare tool_key, claimed ops profile, compatibility range  
2. Discover via sanitized `tools/list` / published schema  
3. Map (auto candidates + explicit writes)  
4. Validate with verification harness  
5. Verify **operation-specific** live / attested probes before production create
   handoff; stamp `runtime_verified` only via §6  
6. Register in catalog (fixture or future follow-up store)  
7. Revalidate on version/fingerprint/TTL/mapping/permission/destination change  
8. Deprecate obsolete server versions with migration notes  

**Compliance:** sanitizer; per-op status; partial support; no credential
storage; no server-to-server proxy; no mandatory native tracker duplicate for
verification; RBAC (ADR 0016) and HITL (ADR 0010) unchanged for Kernector
tools; pinning tests under `test/spikes/649_external_mcp/` (promote to
`test/architecture/` via follow-up).

## Consequences

### Positive

- Path B (#655) has clear matrices and fail-closed trust rules.
- Create↔`runtime_verified` circularity is broken via `capability_probe`.
- New external tools onboard via fixture + mappings + harness, not a new spike.
- Aligns with ADR 0017 capability tiers and security fail-closed posture.

### Negative / follow-ups

- Offline fixtures leave create rows at `schema_supported`, so create handoff
  stays blocked until an accepted probe stamps `runtime_verified` (#655).
- Live Cloud/DC runtime verification remains environment-dependent; offline
  fixtures may lag package versions (RQ-6, RQ-7).
- Exact production TTL defaults remain RQ-2 / RQ-8; spike gate uses a documented
  default and enforces freshness / `revalidation_due_at` / scope mismatch.
- Trustworthy stamps without native read-back require observed transcripts or
  operator attestation (RQ-4 refined, not eliminated).
- Production Capability Registry persistence remains optional follow-up (RQ-9).

## Rejected alternatives

| Alternative | Why rejected |
| --- | --- |
| Fully automatic write mapping from schemas | Too unsafe; ambiguous multi-tool schemas |
| Register external tools in `McpToolRegistry` | Wrong ownership; confuses Kernector MCP with client MCP |
| Require every tool to support every operation | Unnecessary; partial support is normal |
| Credential proxy / Kernector-held external MCP tokens for path B | Security / confused deputy |
| Require native Kernector tracker connection to verify external MCP | Duplicates path B; rejected for verification and create |
| Stamp `runtime_verified` from schema / simulation / bare client claim | Conflates layers; unsafe |
| Treating Cursor/Claude as required runtime | IDE-agnostic PoC + verification procedure are the contract |
| Weakening RBAC/HITL/metadata/dup prevention to break the cycle | Security regression |

## Unresolved research questions

See `docs/spikes/649-external-mcp-execution/coverage.md` (RQ-1…RQ-9).

## Pinning tests

- `test/spikes/649_external_mcp/` — sanitizer, inventory/mapper, catalog/harness,
  trust/handoff/outcomes, first-use probe, live verification gating,
  second-tool onboarding
- PoC: `docs/spikes/649-external-mcp-execution/poc/run_poc.py` (+
  `capture_live_mcp.py`)
- Procedure: `verification-procedure.md`

## Related docs

- [ARCHITECTURE.md](../../ARCHITECTURE.md) — MCP + work-item create sections
- Spike folder: `docs/spikes/649-external-mcp-execution/`
- ADR 0010, 0014, 0016, 0017; #410, #648, #650–#655
