# Duplicate prevention and recovery — guarantee split (#649)

Approval ≠ idempotency ([ADR 0010](../../adr/0010-mcp-side-effect-tools-shared-registry-hitl.md) §7).

Layers stay separate: capability verification ≠ metadata validation ≠
execution authorization ≠ per-execution outcome verification (ADR 0018 §4).

| Scenario | Kernector-controlled | Requires external-client cooperation |
| --- | --- | --- |
| First-use `capability_probe` | HITL + isolated project; single-use probe handoff; no production create semantics | Client runs probe on authorized MCP; returns transcript or operator attestation |
| Production create without `runtime_verified` | Block handoff | N/A |
| Replayed handoff / consumed approval | Reject or return recorded outcome (#652) | Client must not bypass Kernector and call tracker MCP twice for the same intent |
| Expired approval / handoff | Block; require re-approval | Client must refresh handoff |
| Concurrent clients | Workspace/user-scoped proposal + handoff records | Coordination outside Kernector is best-effort |
| Timeout / lost ack after client called tracker MCP | Record `ambiguous`; no blind Kernector retry | Client must report result or user reconciles in tracker |
| Client crash mid-write | No stale execute after restart; process-local draft may be lost (#651) | Tracker may already have the issue |
| Unknown write outcome | Surface ambiguity; never silent success | Optional later reconciliation if Kernector has native connection (#653) — **not required** to stamp capability via transcript/attestation |
| Client asserts `runtime_verified` | Reject as false claim unless accepted probe | Client must not self-stamp |
| Simulated / schema-only evidence | Never stamp `runtime_verified` | N/A |
| Client-generated token alone | **Does not** prevent provider-side duplicates | Provider/client idempotency keys if any |

## Outcome tags (align #648)

| Tag | Verified success? |
| --- | --- |
| `handed_off` | No |
| `client_reported` | No |
| `created` | Yes only with identifier + trustworthy `verification_source` (`provider_response` or `reconciliation`) |
| `failed` | No |
| `ambiguous` | No |
| `rejected` | No |

`verification_source=external_client_report` alone must **not** produce
`created` (spike `outcomes.py`; proposed #648/#655 clarification).
