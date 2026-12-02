-- Speed exact duplicate lookups by content fingerprint and provider hash (#381).

CREATE INDEX IF NOT EXISTS catalog_documents_by_content_fingerprint
    ON catalog_documents (workspace_id, content_fingerprint)
    WHERE content_fingerprint IS NOT NULL;

CREATE INDEX IF NOT EXISTS catalog_documents_by_provider_content_hash
    ON catalog_documents (workspace_id, provider_content_hash)
    WHERE provider_content_hash IS NOT NULL;
