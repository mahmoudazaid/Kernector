# Proposed follow-up implementation tickets (#649 research)

Do **not** implement in #649. Open GitHub issues only with explicit approval
after ADR 0018 lands. Avoid duplicate tickets — fold into existing #650–#655
where ownership already exists.

## Mandatory production follow-ups (Capability Registry / verification)

| Work | Owner | Notes |
| --- | --- | --- |
| Production client-mediated create + first-use `capability_probe` gates | **#655** | Implement ADR 0018 layers; consume matrices + `verification-procedure.md`; no mega-registry unless RQ-9 says persist |
| Align #648 `CreateOutcome` (reject bare `external_client_report` as verified `created`) | **#655** (or one linked child) | Do not silently rewrite closed #648 |
| Persist External Capability Catalog (optional) | **New ticket only if RQ-9 chooses persistence** | Otherwise curated mappings under #655 suffice |
| Promote spike harness / first-use probe tests into `test/architecture/` | **New ticket** (or #655 CI slice) | Keep contract pins in CI |
| Semantic mapping config format + CI validation | **New ticket**; consumed by #655 | Explicit write maps for new tools |
| Stale-capability revalidation UX / job | **New ticket** (RQ-2 / RQ-8) or #655 UX slice | Fingerprint/TTL/mapping/destination downgrade |

## Already-owned adjacent tickets (do not duplicate)

| Work | Owner |
| --- | --- |
| Proposal freeze / approval binding | **#651** |
| Execution records / idempotency | **#652** |
| Optional native reconciliation | **#653** |
| Chat / MCP surfaces / elicitation | **#654** |
| AI suggestion trust when meta non-authoritative | **#650** |

#655 must **not** silently absorb a full production mega-registry unless a
dedicated follow-up owns that work.
