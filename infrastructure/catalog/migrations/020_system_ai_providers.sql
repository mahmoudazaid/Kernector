-- Split System AI into provider connections, models, and defaults (#465 UX).
-- Forward-only; system_ai_configuration from #019 remains for legacy/promotion readers.

CREATE TABLE IF NOT EXISTS deployment_ai_provider_connections (
    provider TEXT NOT NULL,
    display_name TEXT NOT NULL,
    base_url TEXT,
    request_timeout REAL NOT NULL,
    probe_timeout REAL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider),
    CHECK (status IN ('configured', 'disabled')),
    CHECK (provider IN ('openrouter', 'ollama'))
);

CREATE TABLE IF NOT EXISTS deployment_ai_provider_models (
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    display_name TEXT,
    supports_chat INTEGER NOT NULL DEFAULT 1 CHECK (supports_chat IN (0, 1)),
    supports_embedding INTEGER NOT NULL DEFAULT 0 CHECK (supports_embedding IN (0, 1)),
    created_at TEXT NOT NULL,
    PRIMARY KEY (provider, model_id),
    FOREIGN KEY (provider) REFERENCES deployment_ai_provider_connections (provider)
);

CREATE INDEX IF NOT EXISTS deployment_ai_provider_models_by_provider
    ON deployment_ai_provider_models (provider);

CREATE TABLE IF NOT EXISTS system_ai_defaults (
    id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
    chat_provider TEXT,
    chat_model TEXT,
    embedding_provider TEXT,
    embedding_model TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
