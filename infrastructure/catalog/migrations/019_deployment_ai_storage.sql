-- Deployment-scoped AI credentials + general SystemAiConfiguration (#520).
-- Forward-only; workspace_ai_* tables from #014/#016 remain for legacy/recovery.
-- Transaction control is owned by apply_migrations.

CREATE TABLE IF NOT EXISTS deployment_ai_credentials (
    id TEXT NOT NULL,
    provider TEXT NOT NULL,
    encrypted_secret BLOB NOT NULL,
    nonce BLOB NOT NULL,
    encryption_key_version INTEGER NOT NULL,
    key_hint TEXT NOT NULL,
    status TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    rotated_at TEXT,
    PRIMARY KEY (id),
    CHECK (status IN ('active', 'disabled', 'revoked'))
);

CREATE UNIQUE INDEX IF NOT EXISTS deployment_ai_credentials_active_provider
    ON deployment_ai_credentials (provider)
    WHERE status = 'active';

CREATE INDEX IF NOT EXISTS deployment_ai_credentials_by_provider
    ON deployment_ai_credentials (provider);

CREATE TABLE IF NOT EXISTS system_ai_configuration (
    id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
    primary_provider TEXT NOT NULL,
    provider_base_url TEXT,
    credential_id TEXT,
    default_chat_model TEXT NOT NULL,
    allowed_chat_models_json TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    provider_timeout REAL NOT NULL,
    ollama_base_url TEXT,
    ollama_default_model TEXT,
    ollama_timeout REAL,
    ollama_probe_timeout REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (credential_id) REFERENCES deployment_ai_credentials (id)
);

CREATE TABLE IF NOT EXISTS deployment_ai_promotion_state (
    id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
    completed INTEGER NOT NULL CHECK (completed IN (0, 1)),
    source_workspace_id TEXT,
    completed_at TEXT,
    updated_at TEXT NOT NULL
);
