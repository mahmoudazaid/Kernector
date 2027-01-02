# Proposal: typed `code_dependency` impact kind

Status: **proposal for owner approval**. The evaluation contract is unchanged.

## Evidence

Config B and C historical outputs used Graphify evidence IDs and file paths as
`work_item`, `requirement`, or `test` `target_id` values. The current contract
allows only `work_item`, `requirement`, `test`, `conflict`, and
`regression_risk`. Citation validation fail-closes because Graphify evidence
does not support Jira kinds.

## Proposed amendment

If code-usage impact must be scored, add a typed `code_dependency` kind whose
targets are code identities, not Jira IDs.

Constraints:

- Keep code evidence distinct from Jira requirements and tests.
- Preserve backward compatibility for existing kinds.
- Do not put SDLC-specific assumptions into the domain-agnostic core.
- ADR 0022 remains Proposed. Production Graphify integration stays deferred
  under #731.

Do not add `code_dependency` to `ALLOWED_IMPACT_KINDS` until the owner approves
the contract amendment.
