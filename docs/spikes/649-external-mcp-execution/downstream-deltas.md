# Downstream contract / AC deltas (#649)

Proposed clarifications only. Ticket bodies should be updated via issue comments
after ADR 0018 merges (not silently rewritten mid-spike without notice).

## #648 (create contract) — closed; gap owned by #655

- Shipped #648 still allows `created` + `external_client_report` as verified
  success. ADR 0018 + this spike reject that; **#655** (or a linked follow-up)
  must align production `CreateOutcome` before client-mediated create ships.
- Spike already rejects elevation without `provider_response` /
  `reconciliation`.
- Reserve handoff binding fields for #655 documentation cross-links.

## #650 (AI suggestions)

- When assignable/allowed-value meta is non-authoritative, suggestions must be
  unverified / `needs_input`; never imply assignability from recommendations.

## #651 (proposal / freeze / approval)

- Handoff issuance only from approved frozen proposal; bind
  `approved_payload_hash` (spike `HandoffDescriptor`).

## #652 (execution / idempotency)

- Explicit client-mediated states: `handed_off`, `client_reported`, `ambiguous`.
- Publish guarantee split from `guarantee-matrix.md`.

## #654 (surfaces)

- Kernector MCP surfaces only; external tracker MCP stays client-side.
- Document clients lacking elicitation (RQ-5).

## #655 (client-mediated tools)

- Blocked by #649 matrices + ADR 0018.
- **Production** create handoff: refuse when create op is not `runtime_verified`
  (schema_supported / unsupported / unknown / untested / stale / auth failures
  all block production handoff).
- **First-use / revalidation probe:** separate `capability_probe` authorization
  (HITL + isolated project + explicit write map). Must not require prior
  `runtime_verified` or a Kernector-native tracker connection. Stamp only from
  observed transcript or operator attestation — never schema, simulation, or
  bare client claim. Operation-specific stamps only.
- Revalidate on schema/mapping/version/permission/destination change.
- Keep layers separate: capability verification, metadata validation, execution
  authorization, individual outcome verification.
- No server-to-server MCP; no external credential storage.
- Must not implement an undocumented parallel mega-registry (use follow-up if
  persistence is required).
- Consume `verification-procedure.md` for client-agnostic live verification.
