# Workspace AI credential vault master key (#461)

Workspace provider API keys are stored encrypted in SQLite. Encryption uses a
**deployment master key** kept outside the database (environment / secrets
manager). Unrelated commands can load Settings without this key; constructing
the vault fails closed if it is missing or invalid.

## Environment variables

| Variable | Required together | Meaning |
| --- | --- | --- |
| `WORKSPACE_CREDENTIAL_MASTER_KEY` | yes | Base64 that decodes to **exactly 32 bytes** |
| `WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION` | yes | Positive integer written as `encryption_key_version` on new rows |

Set both or neither. Partial configuration is rejected at settings load.

## Generate and set (local `.env`)

```bash
# From the repository root
python -c "import os, base64; print(base64.b64encode(os.urandom(32)).decode())"
```

Add the output to `.env` (copied from `.env.example`):

```env
WORKSPACE_CREDENTIAL_MASTER_KEY=<paste-base64-here>
WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION=1
```

Example (illustrative only — do not reuse):

```env
WORKSPACE_CREDENTIAL_MASTER_KEY=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION=1
```

Confirm length after decode:

```bash
python -c "import base64,os; k=base64.b64decode(os.environ['WORKSPACE_CREDENTIAL_MASTER_KEY'], validate=True); assert len(k)==32"
```

## Operational notes

* Treat the master key like a root secret: do not commit it, log it, or put it
  in issue trackers.
* Keep the same key across restarts for a given deployment. Changing it without
  a migration makes existing vault ciphertext unreadable.
* **Master-key migration / re-encryption is outside #461.** Captured ciphertext
  remains decryptable offline while the unchanged master key is known; durability
  depends on key secrecy, not ciphertext erasure alone.
* Provider env keys (`OPENROUTER_API_KEY`, etc.) are **not** a runtime path after
  #531. Use them only as one-time input to `migrate_env_ai` (see Env → deployment
  migration / #466 below). Live chat/embedding resolve from System AI Providers +
  Defaults only; missing defaults fail closed.

## Deployment AI promotion (#520)

Self-hosted v1 stores **deployment-scoped** credentials and one general
`SystemAiConfiguration`. Historical `workspace_ai_*` tables remain for recovery.

Promote offline after SQLite DDL (Compose `presentation.cli.migrate` runs this
after SQLite and before env AI migration / Chroma):

```bash
uv run python -m presentation.cli.migrate_deployment_ai --from-workspace <workspace_id>
```

Optional Compose env: `DEPLOYMENT_AI_FROM_WORKSPACE=<workspace_id>` (required when
more than one Workspace has legacy AI rows).

Promotion needs the vault master key only when it has legacy credentials to
decrypt. With no legacy AI rows it completes without a key; with legacy rows and
no key it fails closed and leaves the catalog unpromoted.

**Timeout / Ollama defaults** during promotion come from trusted Settings
(`OPENROUTER_TIMEOUT` / provider timeouts, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`,
`OLLAMA_TIMEOUT`). `ollama_probe_timeout` reuses `OLLAMA_TIMEOUT` until a
dedicated setting exists. Legacy profiles have no allowlist: promoted
`allowed_chat_models` starts as the singleton default chat model.

### Rollback / recovery

* **Before promotion:** restore the pre-migrate SQLite backup from
  `migrate_sqlite` (catalog backups under the catalog parent `backups/` dir).
* **Incomplete promotion:** the transaction rolls back; legacy `workspace_ai_*`
  rows are unchanged; deployment tables stay empty / unmarked.
* **Completed promotion:** `deployment_ai_promotion_state` records the source
  Workspace. Rerunning with the same source is idempotent; a different
  `--from-workspace` fails without mutation. To roll back fully, restore a
  pre-promotion database backup (do not delete legacy rewrite/judge rows by hand
  as a recovery strategy).
* Migration stdout/stderr never includes API keys or plaintext secrets.

## Deployment AI provider registry (#527)

Forward-only catalog migration `022_system_ai_registry_v527.sql` (after
`021_provider_model_capability_status.sql`) rebuilds provider connections
(`active|disabled|revoked`) and model allowlists (`enabled`, `updated_at`,
`capability_status`), then seeds from `system_ai_configuration` (#520)
with explicit ownership (never inventing provider from model-id prefixes).
Connection rows carry **no** credential reference; `deployment_ai_credentials`
are preserved byte-for-byte and resolved active-by-provider at read time.

### Rollback / recovery

* **Forward-only:** there is no down migration for #527.
* **Rollback:** restore the **whole** pre-migration SQLite catalog backup
  (same backup path used by `migrate_sqlite` under the catalog parent
  `backups/` dir).
* **Failed migration:** the `schema_version` transaction rolls back; prior
  schema and data remain unchanged. Retry after fixing the failure.
* **Successful migration:** re-running `apply_migrations` is a no-op via
  `schema_version`. Credentials are never rewritten by this migration.
* Migration logs must not include API keys or plaintext secrets.

## Deployment AI inheritance (#521)

Runtime resolution no longer reads `workspace_ai_profiles` for model-backed
workflows. Every Workspace inherits the same general `SystemAiConfiguration`:

* `chat` → default chat model (or an allowlisted user preference)
* `rewrite` → same validated chat selection
* `embedding` → system embedding model (OpenRouter credential required)
* `judge` → optional deployment default from **AI Defaults** (Settings-only;
  missing or ineligible fails closed). Workflow owners supply rubric and
  scoring. Legacy `RAG_JUDGE_*` may still mark transitional readiness until
  [#577](https://github.com/mahmoudazaid/Kernector/issues/577), but never
  supplies the deployment Judge model.

Authorization and document catalogs stay Workspace-scoped; only AI configuration
is shared. Changing the shared embedding model changes the #380 processing
fingerprint for every Workspace. Use
`composition.providers.reindex_inventory.list_workspaces_needing_embedding_reindex`
to list Workspaces whose READY indexes are NULL or mismatched; per-Workspace
retrieval still fails closed via `require_ready_processing_fingerprint` so old
and new embeddings cannot mix.

### Env → deployment migration (#466)

Compose oneshot `presentation.cli.migrate` runs env AI migration **after**
successful `#520` and **before** Chroma:

```bash
uv run python -m presentation.cli.migrate_env_ai
```

Fill-gaps only (SQL wins): never overwrite existing connections, credentials,
enabled states, defaults, or capability evidence. OpenRouter/Ollama cards and
`OPENROUTER_*` / `OLLAMA_*` defaults are gap-filled when representable;
`openai` / `anthropic` / `gemini` as `LLM_PROVIDER` skip with no writes (and
have **no** runtime path after #531 — configure OpenRouter/Ollama in Settings).
Requires the vault master key when inserting an OpenRouter API key. Without the
vault, OpenRouter-primary installs soft-skip the whole migrate (exit 0). When
chat is Ollama-representable and an OpenRouter key is present without the vault,
migrate still writes the Ollama connection + chat default and soft-skips only
the OpenRouter credential/embedding side (set the vault key and re-run migrate
to finish embedding). Ollama connections are created only when `OLLAMA_BASE_URL`
is set or `LLM_PROVIDER=ollama` with `OLLAMA_MODEL`; non-loopback plain-HTTP
Ollama URLs soft-skip (same rule as System AI store). When OpenRouter is
representable, embedding migrates the effective Settings value (including the
hard-coded `OPENROUTER_EMBEDDING_MODEL` default).

**Known behavior change:** Env Rewrite with `LLM_PROVIDER=ollama` used OpenRouter
(`OPENROUTER_REWRITE_MODEL` or `OPENROUTER_MODEL`). After migration, Rewrite
inherits the Chat default (Ollama). `OPENROUTER_REWRITE_MODEL` is not migrated
as a separate default.

### Runtime after cutover (#531)

System AI Providers + Defaults are the **sole** runtime source for chat,
rewrite, embedding, and Judge. Missing defaults fail closed
(`ProfileNotFoundError: profile not found`). `WORKSPACE_AI_ENV_FALLBACK*` env
vars are ignored leftovers — safe to delete; they do not enable env AI.
Configure providers in **AI Providers** / **AI Defaults**; Generation
parameters keeps only temperature, max tokens, and top_p.

### Default Judge (#576)

Admins set the optional deployment Judge under **AI Defaults** (third SoftSelect
alongside Chat and Embeddings). Only eligible chat-capable models appear.
Saving Chat or Embeddings without touching Judge leaves the stored Judge pair
unchanged (including a saved-but-ineligible pair). To clear an ineligible Judge,
choose “No Judge default (unset)” and save, or replace it with a new eligible
model. Disable/remove of a provider or model still referenced as Judge is
blocked until clear or reassignment. Judge-only breakage does not set shared
`configuration_requires_attention` (that flag stays chat + embedding).

## Related

* Template comments: [`.env.example`](../.env.example)
* Issue: [#461](https://github.com/mahmoudazaid/Kernector/issues/461)
* Issue: [#466](https://github.com/mahmoudazaid/Kernector/issues/466)
* Issue: [#520](https://github.com/mahmoudazaid/Kernector/issues/520)
* Issue: [#521](https://github.com/mahmoudazaid/Kernector/issues/521)
* Issue: [#527](https://github.com/mahmoudazaid/Kernector/issues/527)
* Issue: [#531](https://github.com/mahmoudazaid/Kernector/issues/531)
* Issue: [#576](https://github.com/mahmoudazaid/Kernector/issues/576)
* Issue: [#577](https://github.com/mahmoudazaid/Kernector/issues/577)
