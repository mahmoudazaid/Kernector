-- Contract revisions and explicit pair selection (#737). Workspace-scoped.

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);

INSERT INTO schema_version (version)
SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM schema_version);

CREATE TABLE IF NOT EXISTS contract_revisions (
    revision_id TEXT NOT NULL COLLATE BINARY,
    workspace_uuid TEXT NOT NULL COLLATE BINARY,
    project_id TEXT NOT NULL COLLATE BINARY,
    contract_id TEXT NOT NULL COLLATE BINARY,
    content_fingerprint TEXT NOT NULL COLLATE BINARY,
    original_bytes BLOB NOT NULL,
    referenced_documents_json TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    normalized_bytes BLOB,
    normalized_fingerprint TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (revision_id),
    UNIQUE (workspace_uuid, project_id, contract_id, content_fingerprint)
);

CREATE INDEX IF NOT EXISTS idx_contract_revisions_history
    ON contract_revisions (workspace_uuid, project_id, contract_id, created_at);

CREATE TABLE IF NOT EXISTS comparison_pair_selections (
    workspace_uuid TEXT NOT NULL COLLATE BINARY,
    project_id TEXT NOT NULL COLLATE BINARY,
    contract_id TEXT NOT NULL COLLATE BINARY,
    baseline_revision_id TEXT NOT NULL COLLATE BINARY,
    candidate_revision_id TEXT NOT NULL COLLATE BINARY,
    PRIMARY KEY (workspace_uuid, project_id, contract_id)
);
