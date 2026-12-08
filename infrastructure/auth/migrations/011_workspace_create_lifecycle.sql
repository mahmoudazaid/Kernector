-- Workspace create ownership + lifecycle audit (#583).
-- created_by_user_id is nullable so migrated legacy rows stay NULL.

ALTER TABLE auth_workspaces
    ADD COLUMN created_by_user_id TEXT COLLATE BINARY;

CREATE TABLE IF NOT EXISTS auth_workspace_lifecycle_audit (
    event_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    actor_user_id TEXT NOT NULL COLLATE BINARY,
    action TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT COLLATE BINARY,
    outcome TEXT NOT NULL COLLATE BINARY,
    detail_code TEXT COLLATE BINARY,
    CHECK (outcome IN ('succeeded', 'denied', 'invalid')),
    CHECK (
        action IN ('workspace.create')
    )
);

CREATE INDEX IF NOT EXISTS idx_auth_workspace_lifecycle_audit_occurred
    ON auth_workspace_lifecycle_audit (occurred_at);

CREATE INDEX IF NOT EXISTS idx_auth_workspace_lifecycle_audit_workspace
    ON auth_workspace_lifecycle_audit (workspace_id, occurred_at);
