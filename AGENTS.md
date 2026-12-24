# AGENTS.md — Kernector coding agents

Mandatory instructions for AI coding agents working in this repository. Human contributors follow the same ADR discovery and compliance rules.

## Before you plan, implement, or review

1. Read [ARCHITECTURE.md](ARCHITECTURE.md) for layer and dependency rules.
2. Read [ADR 0017 — Architecture Governance and Extension Standards](docs/adr/0017-architecture-governance-and-extension-standards.md).
3. Inspect [docs/adr/](docs/adr/) and its index, if present; identify and read every applicable ADR, including supersessions, before proposing a design or writing code. If required documents are missing, report the blocker rather than inventing rules.
4. Record applicable ADRs and the decision to create, amend or skip an ADR in the plan. For ADR 0017 §1 triggers, draft the decision before implementation approval; obtain explicit approval before implementing it.
5. If a change contradicts an Accepted ADR, stop the conflicting work, cite the conflict and obtain explicit approval to amend or supersede it. Do not silently diverge or treat a draft as accepted.
6. Respect the requested scope: planning-only and research-only work must not become production implementation or unauthorized ticket changes.

## Extension work

When adding or changing Tools, Connectors, MCP integrations, AI Providers, Domain Packs, Workflows, Storage Adapters or Notification Channels:

- Follow ADR 0017 §§3–7 and the specific governing ADRs.
- Keep the core domain-agnostic, ports provider-/framework-agnostic, and tools client-agnostic; reuse shared use cases across supported surfaces.
- Inspect existing registries, ports and contracts before proposing new abstractions.
- Define operation-specific capability requirements and distinguish declared, schema-supported and runtime-verified evidence from availability and probe outcomes. Never infer semantic support from a tool name or schema alone.
- For external MCP tools, follow §4.1: client-mediated discovery, explicit semantic mapping where needed, scoped verification, version/freshness checks, reusable contract fixtures and fail-closed handling of unknown capabilities. Do not assume access to external credentials or tools.
- Treat client metadata and execution reports as untrusted; enforce trusted workspace/project context, RBAC, shared approval and execution safeguards independently.
- Pin enforceable decisions with architecture or contract tests; record non-enforceable gaps and proposed follow-ups without claiming they are implemented.
- Cite issue ↔ ADR ↔ contract ↔ tests in the PR description.

## Enforcement and verification

Inspect the current CI configuration and contributor commands before claiming enforcement. Existing documented commands include:

- Python: `uv run pytest` (architecture and contract suites where collected).
- Web: lint, typecheck, test, build.
- API contract: `npm run api:check` in `web/`.

Run relevant checks for the requested change; report commands, results and any checks not run. Do not weaken gates to land a feature; obtain approval for any change to the governing decision first. During PR review, verify compliance and report concrete violations rather than modifying code unless requested.

## Docs map

| Doc | Use for |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Layers, dependency arrows, operational architecture |
| [docs/adr/](docs/adr/) | Decision records and supersessions |
| [ADR 0017](docs/adr/0017-architecture-governance-and-extension-standards.md) | Governance and extension standards |
| [packs/software_delivery/README.md](packs/software_delivery/README.md) | Example pack/tool/MCP contracts |
| [README.md](README.md) | Product overview and operator entrypoints |
| [data/eval/spikes/734/deliverables/733/README.md](data/eval/spikes/734/deliverables/733/README.md) | Permanent #733 eight-tab dashboard contract |
| [docs/spikes/734-planning-time-change-impact/README.md](docs/spikes/734-planning-time-change-impact/README.md) | Planning-time change-impact evaluation index |
