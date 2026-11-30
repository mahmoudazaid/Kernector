-- Workspace-scoped Jira Data Center Hub credentials and hashed OAuth state (#452).
-- Transaction control is owned by apply_migrations.
-- Row key: (workspace_id, configured_instance_id, connector_id).
-- One active Hub connection per workspace (UNIQUE workspace_id).
-- Secrets are SecretCrypto envelopes, never plaintext columns.

CREATE TABLE jira_dc_credentials (
    workspace_id TEXT NOT NULL COLLATE BINARY,
    configured_instance_id TEXT NOT NULL COLLATE BINARY,
    connector_id TEXT NOT NULL COLLATE BINARY,
    credential_type TEXT NOT NULL COLLATE BINARY,
    secret_ciphertext BLOB,
    secret_nonce BLOB,
    encryption_key_version INTEGER,
    access_token_expires_at REAL,
    account_name TEXT,
    site_instance_id TEXT,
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
    PRIMARY KEY (workspace_id, configured_instance_id, connector_id)
);

CREATE UNIQUE INDEX jira_dc_credentials_one_per_workspace
    ON jira_dc_credentials (workspace_id);

CREATE TABLE jira_dc_oauth_states (
    nonce_digest TEXT NOT NULL COLLATE BINARY,
    user_id TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT NOT NULL COLLATE BINARY,
    configured_instance_id TEXT NOT NULL COLLATE BINARY,
    connector_id TEXT NOT NULL COLLATE BINARY,
    expires_at REAL NOT NULL,
    PRIMARY KEY (nonce_digest)
);

CREATE INDEX jira_dc_oauth_states_workspace
    ON jira_dc_oauth_states (workspace_id, configured_instance_id, connector_id);
