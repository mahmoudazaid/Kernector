# Reproducible external MCP capability verification (#649)

Client-agnostic procedure. Does **not** require Cursor or Claude Code. Any
authorized MCP client that can `tools/list` and call tools against an isolated
test project is sufficient.

## Layers (do not conflate)

1. **Capability verification** — catalog + this procedure  
2. **Metadata validation** — provenance / freshness / conflicts  
3. **Execution authorization** — production handoff vs `capability_probe`  
4. **Outcome verification** — per-execution `OutcomeRecord`

## Preconditions

- Explicit semantic mapping for write operations under test  
- Sanitized `tools/list` registered in `ExternalCapabilityCatalog`  
- Human approval for the probe  
- Isolated test project (not production) confirmed  
- Kernector does **not** need tracker credentials  

## Steps

1. Export sanitized `tools/list` JSON from the MCP client (strip secrets).  
2. Register inventory; confirm target operation is mapped (`schema_supported`
   or revalidation state). Write ops must be `explicit`.  
3. Call `authorize_capability_probe` (or equivalent #655 gate). Must succeed
   **without** prior `runtime_verified`.  
4. Issue a handoff with `execution_mode=capability_probe` if using handoff
   records.  
5. Client executes the probe against the isolated project.  
6. Return a `ProbeObservationBundle`:
   - Prefer `evidence_kind=observed_mcp_transcript` with sanitized steps.
     Writes need create + follow-up read observing the identifier.
   - Or `operator_attested` with identifier + attestation note after UI check.
7. Evaluate with `evaluate_probe_bundle`. On accept, stamp that operation
   `runtime_verified`.  
8. Re-run production `evaluate_trust` only after the stamp.  

## Must fail (negative cases)

| Case | Expected |
| --- | --- |
| `simulated=True` | No stamp |
| `untrusted_client_claim` | No stamp |
| Schema discovery only | Stays `schema_supported` |
| Client asserts `runtime_verified` without accepted probe | `false_runtime_verified_claim` |
| Blocked probe (`auth_failed` / `rate_limited` / …) | Probe failure status; no stamp |
| Stale fingerprint / mapping / destination change | Downgrade to `stale`; re-probe |

## Simulated vs real

- **Simulated / fixture PoC bundles** exercise the evaluator offline. They are
  labeled `simulated` or documented as fixture observations. They must not be
  cited as live environment verification in matrices.  
- **Real runtime verification** requires this procedure against a live
  authorized client + isolated project. Update `capability-matrix.md` and
  `live-probe-notes.md` only after a real accepted probe.

## Limitation (no Kernector tracker creds)

Without an observed transcript or operator attestation, Kernector cannot
independently confirm the write. Leave the capability unverified; do not invent
`runtime_verified`. Optional later native reconciliation is #653 / RQ-4 — not
required for path B bootstrap.
