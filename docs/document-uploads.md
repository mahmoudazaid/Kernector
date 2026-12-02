# Document uploads: duplicates, replace, and keep-separate

Kernector detects exact-duplicate uploads without treating hashes or file names
as identity. Each upload still receives its own system-managed `source_id`.

## Duplicate detection

After the size check, Kernector:

1. Hashes the raw upload bytes (SHA-256) and looks for a matching
   `provider_content_hash` on a **READY** upload in the same workspace.
2. If there is no raw-hash hit, extracts text and compares the text fingerprint
   against READY uploads and Google Drive documents in the same workspace.

On a match with the default `on_duplicate=reject` policy, `POST /api/v1/documents`
returns **409** `application/problem+json` with `code: duplicate_content` and a
`candidates` list (`source_id`, `source_type`, `file_name`, `updated_at`). Nothing
is written: no catalog row, no blob, no embedding.

## Keep as a separate document

Retry the same upload with multipart form field `on_duplicate=keep_separate`.
Kernector creates a new identity and ingests normally. Existing rows are not
merged or modified.

## Same-name hint

When a create succeeds and another READY upload already uses the same file name
with different content, the **201** body includes `possible_versions_of` (source
ids). This is a suggestion only — nothing is replaced automatically.

## Replace

`PUT /api/v1/documents/{source_id}` keeps the same identity. If the extracted
text and processing profile are unchanged, Kernector updates metadata (and the
blob only when the raw bytes differ) and does **not** re-embed. Changed content
re-ingests as usual.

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
