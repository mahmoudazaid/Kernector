# Coverage checklist (#649)

## Acceptance criteria mapping

| #649 / framework AC | Deliverable | Tests |
| --- | --- | --- |
| Reuse #410 findings | capability-matrix, field-metadata-matrix | DC fixture tests |
| Assignable-user discovery | field-metadata-matrix | classifier |
| Schema ≠ runtime | matrices + ADR 0018 | inventory statuses |
| Missing meta ≠ empty authoritative | fallback-strategy | trust_gate tests |
| Recommendations ≠ validated | fallback-strategy, downstream-deltas | trust tests |
| No duplicate Jira connection | ADR 0018 §1/§6 | first-use probe + PoC offline path |
| No external credentials | sanitizer, ADR | sanitizer + negative fixture |
| Unsupported/unverified documented | matrices | fixtures |
| Approval/security/execution preserved | guarantee-matrix, handoff | handoff/outcome/probe tests |
| Cloud vs DC independent | capability-matrix | both fixtures |
| Field catalog | field-metadata-matrix | — |
| Evidence vs authoritative config | fallback-strategy | historical provenance test |
| Client-mediated + dup prevention | PoC + guarantee-matrix | handoff/outcomes |
| Provider-agnostic / ADO room | ado fixture + second-tool test | harness + ADO probe auth |
| Capability matrix + versions | capability-matrix.md | PoC |
| ADR patterns + lifecycle | ADR 0018 | — |
| Layered verification / no circular bootstrap | ADR 0018 §4–§6, first_use_probe | test_first_use_probe |
| Simulated ≠ runtime_verified | verification-procedure, PoC | simulated probe tests |
| Live prereqs missing → BLOCKED | live_verification + PoC | test_live_verification |
| Live capture tools/list+tools/call | capture_live_mcp + procedure | load_live_capture tests |
| Fallback strategy | fallback-strategy.md | trust tests |
| Reproducible PoC | poc/run_poc.py | PoC run |
| Client-agnostic live procedure | verification-procedure.md | — |
| Registry inventory first | registry-inventory.md | — |
| Unified contract | registry-framework.md + models | catalog tests |
| Operation requirements | operation-requirements.md | completeness in harness |
| MCP tools/list | inventory | classifier |
| Auto vs explicit mapping | mapper | mapper tests |
| Verification harness | verification.py | harness tests |
| Provenance / revalidation | inventory/catalog | fingerprint stale + probe revalidation |
| Safe unsupported/unknown | trust_gate | trust tests |
| Second-tool onboarding | PoC + ADO | assert_second_tool_onboarding |
| Follow-up tickets | follow-up-tickets.md | — |
| Downstream deltas | downstream-deltas.md | — |

## Unresolved research questions

- **RQ-1:** Concrete Azure DevOps/TFS MCP tool inventory (names/versions).
- **RQ-2:** Metadata / catalog freshness TTL (spike default 3600s).
- **RQ-3:** Automated conflict merge policy (currently always block).
- **RQ-4:** Verified per-execution `created` without Kernector-native read-back
  (capability stamps may use transcript/attestation; outcome layer still
  separate).
- **RQ-5:** Reference-client elicitation support for #651/#654.
- **RQ-6:** Exact Jira Cloud MCP package identities/versions.
- **RQ-7:** Whether live DC probes remain rate-limited.
- **RQ-8:** Fingerprint-change policy details (spike: force stale).
- **RQ-9:** Production persisted catalog vs #655 curated mappings only.

## Tests run

```text
uv run pytest test/spikes/649_external_mcp/ -q
# 48 passed

uv run python docs/spikes/649-external-mcp-execution/poc/run_poc.py
# offline OK; LIVE_STATUS=NOT_REQUESTED; exit 0

KERNECTOR_649_LIVE_PROBE=1 uv run python docs/spikes/649-external-mcp-execution/poc/run_poc.py
# LIVE_STATUS=BLOCKED; exit 2 when capture prereqs missing
```
