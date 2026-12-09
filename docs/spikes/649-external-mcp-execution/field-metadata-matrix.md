# Field metadata matrix (#649)

Project-specific field capabilities for Jira Cloud vs Data Center via **external
MCP** (client-mediated). Native #410 REST discovery remains the authoritative
Kernector-managed path when available.

| Field / concern | Jira Cloud (MCP fixture) | Jira DC (`@atlassian-dc-mcp/jira@0.43.2`) | Native #410 supplement |
| --- | --- | --- | --- |
| Assignable users | schema_supported (`lookupJiraAccountId`); live untested | unsupported via MCP | Available via native discovery when connected |
| Issue types / custom types | schema_supported (`getCreateIssueMeta`); live untested | unsupported via MCP | Native create-meta |
| Required fields + defaults | schema_supported via create-meta tool; live untested | unsupported via MCP | Native |
| Priorities | unmapped in Cloud fixture | unsupported via MCP | Native |
| Severities | unsupported (often custom) | unsupported via MCP | Native / custom field |
| Components | unmapped in Cloud fixture | unsupported via MCP | Native |
| Custom fields + allowed values | unmapped in Cloud fixture | unsupported via MCP | Native |
| Link types | unmapped in Cloud fixture | schema_supported (`jira_get_link_types`); runtime historically rate_limited | Native / MCP |
| Workflow transitions | schema_supported (auto map); prefer explicit | schema_supported; runtime historically rate_limited | Native / MCP |

**Invariant:** Missing or failed discovery must **not** be treated as an empty
authoritative assignable/allowed-value list. Status must remain
unsupported / untested / auth_failed / rate_limited as appropriate.
