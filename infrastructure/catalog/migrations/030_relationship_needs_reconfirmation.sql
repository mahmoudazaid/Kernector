-- Relationship reconfirmation flag and reconcile checkpoints (#376).

ALTER TABLE relationships
    ADD COLUMN needs_reconfirmation INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS relationship_reconcile_checkpoints (
    workspace_id TEXT NOT NULL COLLATE BINARY,
    checkpoint_key TEXT NOT NULL COLLATE BINARY,
    status TEXT NOT NULL COLLATE BINARY,
    revision TEXT,
    links_fingerprint TEXT,
    project_id TEXT,
    source_type TEXT,
    source_id TEXT,
    kind TEXT,
    payload TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, checkpoint_key)
);

CREATE INDEX IF NOT EXISTS relationship_reconcile_checkpoints_by_status
    ON relationship_reconcile_checkpoints (workspace_id, status);
