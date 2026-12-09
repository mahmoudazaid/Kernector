# Duplicate prevention and recovery — guarantee split (#649)

Approval ≠ idempotency ([ADR 0010](../../adr/0010-mcp-side-effect-tools-shared-registry-hitl.md) §7).

| Scenario | Kernector-controlled | Requires external-client cooperation |
| --- | --- | --- |
| Replayed handoff / consumed approval | Reject or return recorded outcome (#652) | Client must not bypass Kernector and call tracker MCP twice for the same intent |
| Expired approval / handoff | Block; require re-approval | Client must refresh handoff |
| Concurrent clients | Workspace/user-scoped proposal + handoff records | Coordination outside Kernector is best-effort |
| Timeout / lost ack after client called tracker MCP | Record `ambiguous`; no blind Kernector retry | Client must report result or user reconciles in tracker |
| Client crash mid-write | No stale execute after restart; process-local draft may be lost (#651) | Tracker may already have the issue |
| Unknown write outcome | Surface ambiguity; never silent success | Optional later reconciliation if Kernector has native connection (#653) |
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
