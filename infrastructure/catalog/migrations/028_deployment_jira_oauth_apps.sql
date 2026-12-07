-- Deployment-scoped Jira OAuth application settings (#570 / #496 Story D).
-- Secrets live in deployment_ai_credentials; this table stores non-secrets only.
-- Transaction control is owned by apply_migrations.

CREATE TABLE IF NOT EXISTS deployment_jira_oauth_apps (
    edition TEXT NOT NULL COLLATE BINARY,
    client_id TEXT NOT NULL COLLATE BINARY,
    redirect_uri TEXT NOT NULL COLLATE BINARY,
    frontend_redirect TEXT NOT NULL COLLATE BINARY,
    credential_id TEXT COLLATE BINARY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (edition),
    CHECK (edition IN ('cloud', 'data_center')),
    CHECK (length(trim(client_id)) > 0),
    CHECK (length(trim(redirect_uri)) > 0),
    CHECK (length(trim(frontend_redirect)) > 0),
    FOREIGN KEY (credential_id) REFERENCES deployment_ai_credentials (id)
);

CREATE INDEX IF NOT EXISTS deployment_jira_oauth_apps_by_credential
    ON deployment_jira_oauth_apps (credential_id);
