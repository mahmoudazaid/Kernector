-- Workspace AI purpose profiles (#463): non-secret provider/model config
-- keyed by exactly one row per (workspace_id, purpose). Secrets stay in
-- workspace_ai_credentials; credential_id is optional for credentialless
-- providers (Ollama) and FK-checked when present.

CREATE TABLE IF NOT EXISTS workspace_ai_profiles (
    id TEXT NOT NULL,
    workspace_id TEXT NOT NULL COLLATE BINARY,
    purpose TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    base_url TEXT,
    credential_id TEXT,
    parameters_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, id),
    UNIQUE (workspace_id, purpose),
    CHECK (purpose IN ('chat', 'rewrite', 'embedding', 'judge')),
    CHECK (status IN ('active', 'disabled')),
    FOREIGN KEY (workspace_id, credential_id)
        REFERENCES workspace_ai_credentials (workspace_id, id)
);

CREATE INDEX IF NOT EXISTS workspace_ai_profiles_by_purpose
    ON workspace_ai_profiles (workspace_id, purpose);
