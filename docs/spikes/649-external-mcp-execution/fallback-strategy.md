# Metadata fallback strategy (#649)

## Trust order

1. **native_discovery** (#410) — authoritative for Kernector-managed path when
   successful.
2. **client_supplied** (external MCP via authorized client) — untrusted claim;
   validate schema bounds; may support **production** handoff only when create
   capability is `runtime_verified` with **explicit** write mapping and complete
   metadata (spike gate). `schema_supported` alone never authorizes production
   create handoff. First-use `capability_probe` is a separate authorization
   path (HITL + isolated project); it does not weaken this production rule.
3. **user_supplied** — unverified unless independently validated (#655 docs).
4. **project_evidence_recommendation** / AI suggestions (#650) — **never**
   authoritative configuration; draft OK, handoff blocked.

## Conflict handling

When native and client_supplied disagree on allowed values or required fields:
**block handoff** and require human resolution. Do not silently merge (RQ-3 for
any future automation).

## Incomplete / failed discovery

| Condition | Draft | Handoff |
| --- | --- | --- |
| Incomplete metadata | Allowed | Blocked |
| create op not `runtime_verified` (incl. schema_supported) | Allowed | Production blocked; probe may be authorized separately |
| create op unsupported / unmapped | Allowed | Blocked (prod + probe) |
| create op untested / stale / auth_failed / rate_limited / runtime_blocked | Allowed | Production blocked; revalidation/retry probe may be authorized |
| Declared-only / automatic write mapping | Allowed | Blocked |
| Injection-like metadata content | Blocked | Blocked |

## Capability catalog interaction

Handoff guidance must consult `CapabilityEvidence` for `create_work_item`.
Partial tool support is normal: missing discovery ops do not remove the tool
from the catalog; they only gate operations that need them.
