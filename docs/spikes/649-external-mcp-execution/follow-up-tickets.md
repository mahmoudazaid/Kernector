# Proposed follow-up implementation tickets (#649 research)

Do **not** implement in #649. Open GitHub issues only with explicit approval
after ADR 0018 lands.

| Proposed title | Why | Suggested owner after #649 |
| --- | --- | --- |
| Persist External Capability Catalog (optional) | If #655 curated mappings are insufficient for multi-tool ops | New ticket; blocked on RQ-9 decision in ADR |
| Promote verification harness into `test/architecture/` | Keep contract tests in CI beside other architecture pins | New ticket |
| Semantic mapping config format + CI validation | Curated explicit maps for new external tools | New ticket; consumed by #655 |
| Stale-capability revalidation UX / job | Fingerprint/TTL downgrade surfacing | New ticket (RQ-2 / RQ-8) |
| Client-mediated create tools (handoff + report) | Product path B | **#655** (blocked by this spike) |
| Proposal freeze / approval binding | HITL | **#651** |
| Execution records / idempotency | Guarantees | **#652** |
| Chat / MCP surfaces | Elicitation UX | **#654** |

#655 must **not** silently absorb a full production mega-registry unless a
dedicated follow-up owns that work.
