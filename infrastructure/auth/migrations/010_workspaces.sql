-- Workspace directory (#457). Insert-only backfill from memberships and
-- active schemes; never UPDATE existing name/lifecycle on re-run.

CREATE TABLE IF NOT EXISTS auth_workspaces (
    workspace_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
    name TEXT NOT NULL COLLATE BINARY,
    lifecycle TEXT NOT NULL COLLATE BINARY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auth_workspaces_lifecycle
    ON auth_workspaces (lifecycle);

INSERT OR IGNORE INTO auth_workspaces (
    workspace_id, name, lifecycle, created_at, updated_at
)
SELECT
    workspace_id,
    workspace_id,
    'active',
    strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
    strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
FROM (
    SELECT workspace_id FROM auth_workspace_memberships
    UNION
    SELECT workspace_id FROM auth_workspace_active_schemes
);
