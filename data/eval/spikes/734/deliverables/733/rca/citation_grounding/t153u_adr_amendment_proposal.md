# Proposed ADR amendment for production code-dependency claims

Status: **proposal for owner approval**. Evaluation-only t153u work does not change Accepted ADRs.

ADR 0020 remains Accepted. ADR 0022 remains Proposed. Production Graphify integration stays deferred under #731.

## Proposed production amendment

If production planning-time impact must score code-usage claims:

- Amend ADR 0020 citation support so typed code-dependency evidence can support code claims without becoming Jira, requirement, or test proof.
- Accept ADR 0022 only after owner approval of the CodeUsageEvidencePort.
- Keep `ALLOWED_IMPACT_KINDS` unchanged until that approval.

Do not implement production Graphify integration in this evaluation correction.
