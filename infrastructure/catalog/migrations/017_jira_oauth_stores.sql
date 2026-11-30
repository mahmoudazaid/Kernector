-- Workspace-scoped Jira Cloud OAuth grants and hashed single-use state (#451).
-- Transaction control is owned by apply_migrations.
-- One grant per workspace; identity key remains (workspace_id, connector_id).

CREATE TABLE jira_oauth_grants (
    workspace_id TEXT NOT NULL COLLATE BINARY,
    connector_id TEXT NOT NULL COLLATE BINARY,
    access_token TEXT,
    refresh_token TEXT,
    access_token_expires_at REAL,
    account_name TEXT,
    site_cloud_id TEXT,
    site_url TEXT,
    site_name TEXT,
    project_keys_json TEXT NOT NULL,
    last_synced_at TEXT,
    last_sync_new INTEGER,
    last_sync_updated INTEGER,
    last_sync_unchanged INTEGER,
    last_sync_removed INTEGER,
    last_sync_failed INTEGER,
    reauthorization_required INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (workspace_id, connector_id)
);

CREATE UNIQUE INDEX jira_oauth_grants_one_per_workspace
    ON jira_oauth_grants (workspace_id);

CREATE TABLE jira_oauth_states (
    nonce_digest TEXT NOT NULL COLLATE BINARY,
    user_id TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT NOT NULL COLLATE BINARY,
    expires_at REAL NOT NULL,
    PRIMARY KEY (nonce_digest)
);
