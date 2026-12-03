-- Workspace security audit events (#450). Orthogonal to auth_rbac_audit (#538).

CREATE TABLE IF NOT EXISTS auth_audit_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL COLLATE BINARY UNIQUE,
    actor_user_id TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT NOT NULL COLLATE BINARY,
    action TEXT NOT NULL COLLATE BINARY,
    resource_kind TEXT NOT NULL COLLATE BINARY,
    resource_id TEXT COLLATE BINARY,
    outcome TEXT NOT NULL COLLATE BINARY,
    occurred_at TEXT NOT NULL,
    CHECK (outcome IN ('allowed', 'denied', 'error'))
);

CREATE INDEX IF NOT EXISTS idx_auth_audit_events_workspace_occurred
    ON auth_audit_events (workspace_id, occurred_at);
