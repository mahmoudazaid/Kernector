# Reproducible external MCP live verification (#649)

Client-agnostic. Does **not** require Cursor or Claude Code. Any authorized MCP
client/server that can answer `tools/list` and `tools/call` against an
**isolated test project** is enough. Kernector never stores tracker credentials
and never requires a duplicate native tracker connection.

## What counts as live

| Artifact | Live? |
| --- | --- |
| Offline fixtures under `fixtures/` | **No** |
| Imported published JSON schemas | **No** |
| PoC offline fixture observation bundles | **No** (evaluator unit only) |
| `evidence/live-capture.example.json` | **No** (template) |
| Sanitized capture with `live: true` + real `tools/list` + real `tools/call` steps | **Yes** |

## Layers (do not conflate)

1. **Capability verification** — catalog + this procedure  
2. **Metadata validation** — provenance / freshness / conflicts  
3. **Execution authorization** — production handoff vs `capability_probe`  
4. **Outcome verification** — per-execution `OutcomeRecord`

## Prerequisites

1. An MCP server you are already allowed to use (Cloud/DC/ADO/etc.), launched
   via **your** client config — not Kernector-held tokens.
2. An isolated test project/board (not production).
3. Explicit human approval to create one probe work item.
4. Explicit semantic mappings for write ops under test.
5. Python env with repo deps (`uv`).

## Exact setup commands

### A. Capture via stdio MCP helper (provider-independent)

```bash
# From repo root. Replace the MCP launch command with your authorized server.
export KERNECTOR_649_MCP_COMMAND='npx -y <your-authorized-mcp-package>'
export KERNECTOR_649_LIVE_PROJECT_REF='KERNECTORPROBE'

uv run python docs/spikes/649-external-mcp-execution/poc/capture_live_mcp.py \
  --tool-key jira_cloud_mcp \
  --server-identity 'your-mcp-server-id' \
  --create-tool createJiraIssue \
  --create-args '{"projectKey":"KERNECTORPROBE","summary":"649 live probe","issueTypeName":"Task"}' \
  --read-tool searchJiraIssuesUsingJql \
  --read-args-template '{"jql":"key = {identifier}"}' \
  --meta-tool listJiraProjectIssueTypesMetadata \
  --meta-args '{"projectKey":"KERNECTORPROBE"}' \
  --explicit-map create_work_item=createJiraIssue \
  --explicit-map search_work_items=searchJiraIssuesUsingJql \
  --explicit-map discover_issue_types=listJiraProjectIssueTypesMetadata \
  --out /tmp/kernector_649_live_capture.json
```

Tool names differ by provider (Jira DC `jira_createIssue`, ADO
`wit_create_work_item`, …). Map explicitly; do not invent support from names
alone.

### B. Capture via any other authorized MCP client

1. Call MCP `tools/list`; sanitize; save as `tools_list`.
2. With HITL approval, call metadata discovery tool(s) in the isolated project.
3. Call create tool once; record sanitized arguments + result.
4. Call a follow-up read/search that observes the created identifier.
5. Assemble JSON matching `evidence/live-capture.example.json` shape with
   `"live": true` (do **not** commit secrets; do not use the example file path).

### C. Run PoC live verification

```bash
KERNECTOR_649_LIVE_PROBE=1 \
KERNECTOR_649_LIVE_CAPTURE_JSON=/tmp/kernector_649_live_capture.json \
KERNECTOR_649_LIVE_PROJECT_REF=KERNECTORPROBE \
KERNECTOR_649_LIVE_APPROVED_BY="$USER" \
KERNECTOR_649_LIVE_ISOLATION_CONFIRMED=1 \
  uv run python docs/spikes/649-external-mcp-execution/poc/run_poc.py
```

## Expected results

| Condition | `LIVE_STATUS` | Exit |
| --- | --- | --- |
| Live not requested (default offline PoC) | `NOT_REQUESTED` | `0` if offline OK |
| Live requested, missing env / capture / isolation | `BLOCKED` | `2` |
| Live capture invalid / fixture / example / tools-list-only | `BLOCKED` | `2` |
| Live probe evaluation rejects transcript | `FAIL` | `1` |
| Offline suite failure | — | `1` |
| Accepted live transcript/attestation | `PASS` | `0` |

On `PASS`, create capability for that tool_key is stamped `runtime_verified`
(operation-specific). Update `capability-matrix.md` / `live-probe-notes.md`
only after a real `PASS` in your environment.

## Trustworthy evidence for the created work item

Acceptable for capability stamp:

- `observed_mcp_transcript` — sanitized create **and** follow-up read/search
  observing the identifier (client-mediated; no Kernector tracker creds), or
- `operator_attested` — human confirms the item in the tracker UI with
  identifier + attestation note.

Not acceptable: schema discovery alone, simulated bundles, bare
`untrusted_client_claim`, tools/list-only JSON, offline fixtures.

Per-execution `created` outcome remains a separate layer (`provider_response` /
`reconciliation`).

## Must fail (negative cases)

| Case | Expected |
| --- | --- |
| `KERNECTOR_649_LIVE_PROBE=1` without capture env | `BLOCKED`, exit 2 |
| `KERNECTOR_649_LIVE_TOOLS_JSON` only | `BLOCKED` (insufficient) |
| Capture under `fixtures/` or `*.example.json` | `BLOCKED` |
| `simulated=True` / missing `live:true` / empty `calls` | Rejected |
| Schema discovery only | Stays `schema_supported` |

## Limitation (no Kernector tracker creds)

Without transcript or operator attestation, leave the capability unverified.
Optional native reconciliation is #653 / RQ-4 — not required for path B
bootstrap and must not force a duplicate tracker connection.
