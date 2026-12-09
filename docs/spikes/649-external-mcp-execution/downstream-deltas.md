# Downstream contract / AC deltas (#649)

Proposed clarifications only. Ticket bodies should be updated via issue comments
after ADR 0018 merges (not silently rewritten mid-spike without notice).

## #648 (create contract)

- Clarify that `created` + `verification_source=external_client_report` requires
  trustworthy provider evidence or reconciliation — bare `client_reported` must
  not be treated as verified success (spike already rejects elevation without
  `provider_response` / `reconciliation`).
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
- Must consult capability evidence before handoff; refuse create guidance when
  create op is unsupported/unknown/unverified/stale per ADR.
- No server-to-server MCP; no external credential storage.
- Must not implement an undocumented parallel mega-registry (use follow-up if
  persistence is required).
