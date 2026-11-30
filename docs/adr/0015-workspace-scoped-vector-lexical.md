# ADR 0015: Workspace-scoped Chroma and lexical retrieval

## Status

Accepted

## Context

[#448](https://github.com/mahmoudazaid/Kernector/issues/448) requires vector and
lexical stores to isolate by trusted `workspace_id`. Project filtering (#373)
is not a cross-workspace security boundary. Trusted selection lands in
[ADR 0014](0014-trusted-workspace-context.md) / #447.

[ADR 0006](0006-workspace-scope-identity.md) keeps ports unscoped and binds one
workspace per adapter at composition. Chroma collection names are capped at 63
characters while `workspace_id` may be 64 characters, so embedding the raw id
in the collection name is unsafe. Case-insensitive filesystems would also
collapse `Acme` and `acme` if the raw id were the directory name.

## Decision

1. **Persist directory per workspace** — Under `CHROMA_PERSIST_PATH`, each
   workspace uses `{root}/{case_safe_dir}/` with the existing `CHROMA_COLLECTION`
   name. `case_safe_dir` is an injective encoding of the exact workspace id
   (UTF-8 hex) so case variants stay distinct on APFS/Windows.

2. **Ports stay unscoped** — `VectorStore` / `LexicalIndex` do not take
   `workspace_id`. Composition binds path + DualWrite/BM25 at construction.
   BM25 hydrates only from that workspace’s Chroma collection. Process caches
   key by the exact `workspace_id` string.

3. **Offline migration only** — Request paths never relocate data. Compose
   `migrate` oneshot runs `presentation.cli.migrate` (SQLite then Chroma)
   before `api`/`mcp`. Non-Compose operators run
   `presentation.cli.migrate_chroma_workspace --owner <id>` where `--owner`
   must equal `DOCUMENT_CATALOG_WORKSPACE_ID`. Flow: stage copy → verify open →
   publish into the workspace directory → write layout marker. Legacy root is
   preserved until publish. Interrupted runs and fresh installs (no legacy
   root) are retryable/idempotent exit 0. When ownership cannot be verified:
   refuse migrate; rebuild that workspace only (empty dir +
   re-ingest/re-sync/re-upload).

4. **Selective process-bound guard** — HTTP chat and upload ingest/replace/delete
   bind catalog/vector/artifact deps to the trusted caller workspace and do not
   require equality with the env catalog id. MCP auth and MCP search remain
   process-bound to `DOCUMENT_CATALOG_WORKSPACE_ID` until every registered MCP
   tool is caller-workspace aware. GitHub OAuth/sync/selection/purge is
   caller-workspace scoped ([#449](https://github.com/mahmoudazaid/Kernector/issues/449)).
   Jira Cloud OAuth/sync/selection/purge is caller-workspace scoped
   ([#451](https://github.com/mahmoudazaid/Kernector/issues/451)). Jira Data
   Center keeps the env-bound `403` (one deployment-wide token and selection).
   Test Design HTTP/MCP and remaining Drive connector paths also retain the
   env-bound `403` until Drive's per-workspace grant store ships.

5. **BM25 after Chroma-only reindex** — `presentation.cli.reindex_filter_metadata`
   rewrites Chroma without DualWrite. There is no HTTP reindex route. Restart
   the API/MCP process after reindex so DualWrite/BM25 re-hydrates from the
   rewritten Chroma collection (cross-process cache invalidation is not
   available).

6. **Project filtering is not isolation** — Association post-filters remain for
   project scope inside a workspace. They are not a substitute for
   workspace-bound stores.

## Consequences

- Operators migrating from a single shared Chroma root must run the offline
  migrate CLI (Compose oneshot or rebuild) before relying on multi-workspace
  retrieval.
- GitHub (#449) and Jira Cloud (#451) grant stores are workspace-scoped. Jira
  Data Center and Drive remain process-bound (DC uses one deployment-wide
  token/selection; Drive until its follow-on issue lands).
- Until the web client ships a workspace picker (`PUT /api/v1/me/workspace`),
  product HTTP keeps ADR 0014’s preferred-env auto-pick among multiple
  memberships so multi-membership users are not locked out. Session selection
  still overrides that preferred id when present.

## Related docs

- [ADR 0006](0006-workspace-scope-identity.md)
- [ADR 0014](0014-trusted-workspace-context.md)
- [#448](https://github.com/mahmoudazaid/Kernector/issues/448)
- [#447](https://github.com/mahmoudazaid/Kernector/issues/447)
- [#449](https://github.com/mahmoudazaid/Kernector/issues/449)
- [#451](https://github.com/mahmoudazaid/Kernector/issues/451)
