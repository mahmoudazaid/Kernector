-- Company/deployment-owned Drive OAuth connections and single-use state.
-- Transaction control is owned by apply_migrations.

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);

INSERT INTO schema_version (version)
SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM schema_version);

CREATE TABLE IF NOT EXISTS drive_oauth_connections (
    connection_id TEXT NOT NULL COLLATE BINARY,
    refresh_token TEXT NOT NULL,
    access_token TEXT,
    account_email TEXT,
    account_email_unverified INTEGER NOT NULL DEFAULT 0,
    granted_scopes_json TEXT NOT NULL,
    reauthorization_required INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (connection_id)
);

CREATE TABLE IF NOT EXISTS drive_oauth_states (
    token TEXT NOT NULL COLLATE BINARY,
    user_id TEXT NOT NULL COLLATE BINARY,
    connection_id TEXT NOT NULL COLLATE BINARY,
    management_context TEXT NOT NULL COLLATE BINARY,
    expires_at REAL NOT NULL,
    PRIMARY KEY (token)
);
