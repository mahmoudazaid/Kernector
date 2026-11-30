-- Workspace-scoped GitHub OAuth connections and hashed single-use state.
-- Transaction control is owned by apply_migrations.

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);

INSERT INTO schema_version (version)
SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM schema_version);

CREATE TABLE IF NOT EXISTS github_oauth_connections (
    workspace_id TEXT NOT NULL COLLATE BINARY,
    access_token TEXT NOT NULL,
    refresh_token TEXT,
    account_login TEXT,
    owner TEXT,
    repo TEXT,
    project_owner TEXT,
    project_number INTEGER,
    connector_id TEXT,
    repositories_json TEXT NOT NULL,
    last_synced_at TEXT,
    last_sync_new INTEGER,
    last_sync_updated INTEGER,
    last_sync_unchanged INTEGER,
    last_sync_removed INTEGER,
    last_sync_failed INTEGER,
    reauthorization_required INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (workspace_id)
);

CREATE TABLE IF NOT EXISTS github_oauth_states (
    state_digest TEXT NOT NULL COLLATE BINARY,
    user_id TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT NOT NULL COLLATE BINARY,
    expires_at REAL NOT NULL,
    PRIMARY KEY (state_digest)
);
