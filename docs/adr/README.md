# Architecture Decision Records

ADRs record significant architectural decisions for Kernector.

**Governance:** [ADR 0017 — Architecture Governance and Extension Standards](0017-architecture-governance-and-extension-standards.md)
defines when an ADR is required, how extensions must plug into shared
contracts, capability evidence tiers, and compliance checkpoints.

**Agent rule:** Before planning, implementing, or reviewing architecture-affecting
work, read ADR 0017 and every ADR listed as applicable. See root
[AGENTS.md](../../AGENTS.md).

## Index

| ADR | Title | Status |
| --- | ----- | ------ |
| [0001](0001-domain-agnostic-knowledge-foundation.md) | Domain-agnostic knowledge foundation | Accepted (Decision 4 superseded for live runtime by 0007 retire JSON) |
| [0002](0002-nextjs-presentation-migration.md) | Next.js presentation migration | Accepted |
| [0003](0003-nextjs-instrument-panel-visual-identity.md) | Next.js Instrument panel visual identity | Accepted |
| [0004](0004-retire-streamlit-presentation.md) | Retire Streamlit presentation | Accepted |
| [0005](0005-consolidate-runtime-contract-on-settings.md) | Consolidate runtime contract on settings | Accepted |
| [0006](0006-workspace-scope-identity.md) | Workspace scope identity | Accepted |
| [0007](0007-composition-pack-adapters.md) | Composition adapters for domain tool packs | Accepted (Decisions 2 & 4 superseded by 0008) |
| [0007](0007-retire-json-document-catalog.md) | Retire JSON document catalog | Accepted |
| [0008](0008-group-modules-by-concern.md) | Group modules by concern | Accepted |
| [0009](0009-prompt-storage-by-role.md) | Prompt storage by role | Accepted |
| [0010](0010-mcp-side-effect-tools-shared-registry-hitl.md) | MCP side-effect tools + shared HITL | Accepted |
| [0011](0011-project-intelligence-foundation.md) | Project Intelligence foundation | Accepted |
| [0012](0012-document-identity-fingerprints-sync-state.md) | Document identity, fingerprints, sync state | Accepted |
| [0013](0013-local-user-auth-and-preferences.md) | Local user auth and preferences | Accepted |
| [0014](0014-trusted-workspace-context.md) | Trusted workspace resolution | Accepted |
| [0015](0015-workspace-scoped-vector-lexical.md) | Workspace-scoped Chroma and lexical retrieval | Accepted |
| [0016](0016-permission-catalog-and-rbac.md) | Permission catalog and scoped RBAC | Accepted |
| [0017](0017-architecture-governance-and-extension-standards.md) | Architecture governance and extension standards | Accepted |
| [0019](0019-shared-operation-progress.md) | Shared operation progress | Accepted |
| [0020](0020-citation-navigation.md) | Citation navigation (shared citation standards) | Accepted |
| [0021](0021-api-contract-change-detection.md) | API contract change detection | Proposed |
| [0022](0022-code-usage-evidence-port.md) | Code-usage evidence port (for #731; from spike #608) | Proposed |

ADR **0018** is reserved by PR #668 (client-mediated work-item execution) and
is not indexed here until that file lands on `main`.

`0007` is used by two files (historical). New ADRs take the next free number
and do not renumber existing files.

## Conventions

1. Filename: `NNNN-kebab-title.md` with a four-digit number.
2. Sections: Status, Context, Decision, Consequences; add Rejected alternatives,
   Migration, and Related docs when useful.
3. Cite GitHub issues and the tests that enforce the decision (or mark a gap).
4. Supersession: newer ADR names what it supersedes; older ADR Status points forward.
