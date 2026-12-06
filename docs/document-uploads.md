# Document uploads: duplicates, versions, and keep-separate

Kernector detects exact-duplicate uploads without treating hashes or file names
as identity. Each new upload still receives its own system-managed `source_id`
unless the caller explicitly confirms a version update for an existing source.

## Duplicate detection

After the size check, Kernector:

1. Hashes the raw upload bytes (SHA-256) and looks for a matching
   `provider_content_hash` on a **READY** upload in the same workspace.
2. If there is no raw-hash hit, extracts text and compares the text fingerprint
   against READY uploads and Google Drive documents in the same workspace.

On a match with the default `on_duplicate=reject` policy, `POST /api/v1/documents`
returns **409** `application/problem+json` with `code: duplicate_content` and a
`candidates` list (`source_id`, `source_type`, `file_name`, `updated_at`). Nothing
is written: no catalog row, no blob, no embedding. Exact duplicates are not a
meaningful replacement path — choose keep-separate or cancel.

## Same-name version candidates

When the upload is not an exact duplicate but a READY upload already uses the
same file name with different content, `POST /api/v1/documents` returns **409**
with `code: version_candidates` and the matching candidates. Nothing is written
until the caller chooses:

- **Replace existing version** — `POST /api/v1/documents/{source_id}/version`
  with an explicit target `source_id` and the new file. Preserves identity and
  `created_at`, replaces stored chunks safely, and bumps `updated_at`.
- **Keep as separate document** — retry create with `on_duplicate=keep_separate`.
- **Cancel** — discard the upload.

A changed file is never silently assumed to replace another document.

## Keep as a separate document

Retry the same upload with multipart form field `on_duplicate=keep_separate`.
Kernector creates a new identity and ingests normally. Existing rows are not
merged or modified. This also skips the version-candidate conflict.

## Version update

`POST /api/v1/documents/{source_id}/version` is the canonical confirmed version
path. If the extracted text and processing profile are unchanged, Kernector
updates metadata (and the blob only when the raw bytes differ) and does **not**
re-embed. Changed content re-ingests as usual. Failed ingest restores or
degrades without corrupting the previous ready source.

## Embedding reuse

When a `keep_separate` upload (or any other ingest) shares exact chunk text with
vectors already stored for the current embedding profile, Kernector reuses those
vectors and embeds only new text. Each identity still gets its own chunk
records and metadata. Legacy rows without `chunk_sha256` /
`embedding_profile` are not reused. Changing the embedding model disables reuse
until a full rebuild (ADR 0012 §8). Fixed-size plain-text windows can miss
reuse after an early insert shifts boundaries (ADR 0012 §7).

## What this does not do

- Semantic or near-duplicate matching
- Collapsing duplicates at retrieval time
- Backfilling hashes for legacy rows
- Silent replacement from file name alone
