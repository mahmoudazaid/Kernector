# External MCP capability matrix (#649)

Verification statuses: `runtime_verified` | `schema_supported` | `unsupported` |
`unavailable` | `untested` | `auth_failed` | `rate_limited` | `runtime_blocked` |
`stale` | `unmapped` | `unknown`.

Evidence tiers map to ADR 0017: Declared / Schema-supported / Runtime-verified.

**Live probes:** Not run in this environment (no authorized Cloud/DC MCP session
configured). All rows below are from published-schema / offline fixtures unless
noted. See `live-probe-notes.md`.

## Jira Data Center — `@atlassian-dc-mcp/jira@0.43.2`

Reference client: scripted PoC (`reference-scripted-poc`). IDE clients (Cursor /
Claude Code) are reference-only and were not required.

| Operation | Status | Tier | Mapping | Tool | Notes |
| --- | --- | --- | --- | --- | --- |
| discover_metadata | unsupported | declared | — | — | No unified create-meta MCP tool (#410) |
| discover_assignable_users | unsupported | declared | — | — | Not MCP-exposed; needs investigation |
| discover_issue_types | unsupported | declared | — | — | #410 |
| discover_create_fields | unsupported | declared | — | — | #410 |
| discover_priorities | unsupported | declared | — | — | |
| discover_severities | unsupported | declared | — | — | |
| discover_components | unsupported | declared | — | — | |
| discover_custom_field_allowed_values | unsupported | declared | — | — | |
| discover_link_types | schema_supported | schema_supported | explicit | jira_get_link_types | Runtime previously 429 (#410) → treat live as `untested`/`rate_limited` until re-probed |
| discover_transitions | schema_supported | schema_supported | explicit | jira_get_transitions | Same rate-limit caveat |
| create_work_item | schema_supported | schema_supported | explicit | jira_create_issue | Write requires explicit mapping |
| update_work_item | schema_supported | schema_supported | explicit | jira_update_issue | Framework op; not #655 create path |
| search_work_items | schema_supported | schema_supported | explicit | jira_search | |
| report_create_result | unmapped | declared | — | — | Kernector-facing (#655), not external MCP |

## Jira Cloud — fixture `atlassian-jira-cloud-mcp@unverified-package`

Exact package identity is **RQ-6** (unresolved). Fixture is schema-shaped only.

| Operation | Status | Tier | Mapping | Tool | Notes |
| --- | --- | --- | --- | --- | --- |
| discover_metadata | unmapped | declared | — | — | No single meta tool name; use field sub-ops |
| discover_assignable_users | schema_supported | schema_supported | explicit | lookupJiraAccountId | Live `untested` |
| discover_issue_types | schema_supported | schema_supported | explicit | getCreateIssueMeta | Live `untested` |
| discover_create_fields | schema_supported | schema_supported | explicit | getCreateIssueMeta | Live `untested` |
| discover_priorities | unmapped | declared | — | — | |
| discover_severities | unsupported | declared | — | — | Often custom-field |
| discover_components | unmapped | declared | — | — | |
| discover_custom_field_allowed_values | unmapped | declared | — | — | |
| discover_link_types | unmapped | declared | — | — | |
| discover_transitions | schema_supported | schema_supported | automatic | getTransitionsForJiraIssue | Auto candidate; prefer explicit for production |
| create_work_item | schema_supported | schema_supported | explicit | createJiraIssue | Live `untested` |
| update_work_item | unmapped | declared | — | — | |
| search_work_items | schema_supported | schema_supported | explicit | searchJiraIssuesUsingJql | |
| report_create_result | unmapped | declared | — | — | #655 |

## Azure DevOps / TFS — offline compatibility fixture only

**No live verification claimed (RQ-1).** Demonstrates second-tool onboarding.

| Operation | Status | Mapping | Tool |
| --- | --- | --- | --- |
| discover_issue_types | schema_supported | explicit | wit_list_work_item_types |
| discover_create_fields | schema_supported | explicit | wit_get_work_item_type_fields |
| create_work_item | schema_supported | explicit | wit_create_work_item |
| update_work_item | schema_supported | explicit | wit_update_work_item |
| search_work_items | schema_supported | explicit | wit_query_work_items |
| discover_assignable_users / transitions / links | unsupported or unmapped | — | — |
