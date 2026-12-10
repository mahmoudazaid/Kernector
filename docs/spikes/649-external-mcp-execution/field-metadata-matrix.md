# Field metadata matrix (#649)

Project-specific field capabilities for Jira Cloud vs Data Center via **external
MCP** (client-mediated). Native #410 REST discovery remains the authoritative
Kernector-managed path when available.

| Field / concern | Jira Cloud (Rovo MCP docs snapshot) | Jira DC (`@atlassian-dc-mcp/jira@0.43.2`) | Native #410 supplement |
| --- | --- | --- | --- |
| Assignable users | schema_supported (`listJiraIssueAssignableUsers`); live untested | unsupported via MCP | Available via native discovery when connected |
| Issue types / custom types | schema_supported (`listJiraProjectIssueTypesMetadata`); live untested | unsupported via MCP | Native create-meta |
| Required fields + defaults | schema_supported (`getJiraIssueTypeMetaWithFields`); live untested | unsupported via MCP | Native |
| Priorities | untested in Cloud fixture | unsupported via MCP | Native |
| Severities | untested (often custom) | unsupported via MCP | Native / custom field |
| Components | schema_supported (`listJiraProjectComponents`); live untested | unsupported via MCP | Native |
| Custom fields + allowed values | untested in Cloud fixture | unsupported via MCP | Native |
| Link types | schema_supported (`listJiraIssueLinkTypes`); live untested | schema_supported (`jira_getIssueLinkTypes`); runtime historically rate_limited | Native / MCP |
| Workflow transitions | schema_supported (`listJiraIssueTransitions`); live untested | schema_supported (`jira_getTransitions`); runtime historically rate_limited | Native / MCP |

**Invariant:** Missing or failed discovery must **not** be treated as an empty
authoritative assignable/allowed-value list. Status must remain
unsupported / untested / auth_failed / rate_limited as appropriate. Uninspected
≠ unsupported.
