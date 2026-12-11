# External MCP capability matrix (#649)

Verification statuses: `runtime_verified` | `schema_supported` | `unsupported` |
`unavailable` | `untested` | `auth_failed` | `rate_limited` | `runtime_blocked` |
`stale` | `unmapped` | `unknown`.

Evidence tiers map to ADR 0017: Declared / Schema-supported / Runtime-verified.

**Production handoff rule:** create handoff requires `runtime_verified` create
evidence. `schema_supported` alone never authorizes production create handoff.

**First-use probe:** `schema_supported` (explicit write map) + HITL + isolated
project may authorize `capability_probe` without prior `runtime_verified` and
without a Kernector-native tracker connection. See ADR 0018 §6 and
`verification-procedure.md`. Simulated / fixture PoC observations exercise the
evaluator only — they do **not** make matrix rows live-verified.

**Live probes:** Not run in default/CI (no authorized MCP capture configured).
All rows below are from published-schema / offline fixtures unless noted. See
`live-probe-notes.md` and `verification-procedure.md`. Requesting live mode
without a real capture yields `LIVE_STATUS=BLOCKED` (exit 2), not success.

## Jira Data Center — `@atlassian-dc-mcp/jira@0.43.2`

Reference client: scripted PoC (`reference-scripted-poc`). IDE clients (Cursor /
Claude Code) are reference-only and were not required.

Tool names and create schema match published package `build/index.js`
(`jira_createIssue` with `projectId` / `issueTypeId`, etc.).

| Operation | Status | Tier | Mapping | Tool | Notes |
| --- | --- | --- | --- | --- | --- |
| discover_metadata | unsupported | declared | — | — | No unified create-meta MCP tool (#410) |
| discover_assignable_users | unsupported | declared | — | — | Not registered in DC MCP 0.43.2 |
| discover_issue_types | unsupported | declared | — | — | #410 |
| discover_create_fields | unsupported | declared | — | — | #410 |
| discover_priorities | unsupported | declared | — | — | |
| discover_severities | unsupported | declared | — | — | |
| discover_components | unsupported | declared | — | — | |
| discover_custom_field_allowed_values | unsupported | declared | — | — | |
| discover_link_types | schema_supported | schema_supported | explicit | jira_getIssueLinkTypes | Live previously 429 (#410) → re-probe may yield `rate_limited` |
| discover_transitions | schema_supported | schema_supported | explicit | jira_getTransitions | Same rate-limit caveat |
| create_work_item | schema_supported | schema_supported | explicit | jira_createIssue | Write requires explicit mapping; handoff blocked until runtime_verified |
| update_work_item | schema_supported | schema_supported | explicit | jira_updateIssue | Framework op; not #655 create path |
| search_work_items | schema_supported | schema_supported | explicit | jira_searchIssues | |
| report_create_result | unmapped | declared | — | — | Kernector-facing (#655), not external MCP |

## Jira Cloud — Atlassian Rovo MCP supported-tools snapshot

Exact installable package identity is **RQ-6** (unresolved). Fixture tool names
come from Atlassian's [supported tools](https://support.atlassian.com/atlassian-rovo-mcp-server/docs/supported-tools/)
page; schemas are illustrative. Live rows remain `untested` until probed.

| Operation | Status | Tier | Mapping | Tool | Notes |
| --- | --- | --- | --- | --- | --- |
| discover_metadata | untested | declared | — | — | No single meta tool; composed from type/field tools |
| discover_assignable_users | schema_supported | schema_supported | explicit | listJiraIssueAssignableUsers | Not `lookupJiraAccountId` (account lookup ≠ assignable list) |
| discover_issue_types | schema_supported | schema_supported | explicit | listJiraProjectIssueTypesMetadata | Live untested |
| discover_create_fields | schema_supported | schema_supported | explicit | getJiraIssueTypeMetaWithFields | Live untested |
| discover_priorities | untested | declared | — | — | Not listed as dedicated tool on docs snapshot |
| discover_severities | untested | declared | — | — | Often a custom field |
| discover_components | schema_supported | schema_supported | explicit | listJiraProjectComponents | Live untested |
| discover_custom_field_allowed_values | untested | declared | — | — | Needs live inventory |
| discover_link_types | schema_supported | schema_supported | explicit | listJiraIssueLinkTypes | Live untested |
| discover_transitions | schema_supported | schema_supported | explicit | listJiraIssueTransitions | Live untested |
| create_work_item | schema_supported | schema_supported | explicit | createJiraIssue | Live untested; handoff blocked until runtime_verified |
| update_work_item | schema_supported | schema_supported | explicit | editJiraIssue | |
| search_work_items | schema_supported | schema_supported | explicit | searchJiraIssuesUsingJql | |
| report_create_result | unmapped | declared | — | — | #655 |

## Azure DevOps / TFS — offline compatibility fixture only

**No live verification claimed (RQ-1).** Demonstrates second-tool onboarding.
Uninspected ops are `untested`, not `unsupported`.

| Operation | Status | Mapping | Tool |
| --- | --- | --- | --- |
| discover_issue_types | schema_supported | explicit | wit_list_work_item_types |
| discover_create_fields | schema_supported | explicit | wit_get_work_item_type_fields |
| create_work_item | schema_supported | explicit | wit_create_work_item |
| update_work_item | schema_supported | explicit | wit_update_work_item |
| search_work_items | schema_supported | explicit | wit_query_work_items |
| discover_assignable_users / transitions / links / priorities / … | untested | — | — |
