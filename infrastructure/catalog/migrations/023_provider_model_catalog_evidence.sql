-- #533: provider-agnostic catalog evidence on #527 registry.
-- Rebuilds connection/model tables to drop closed provider CHECK and unsafe
-- supports_chat DEFAULT 1. Legacy capability columns are not trusted — models
-- are backfilled as unverified with no capabilities / verified_at.
-- Transaction control is owned by apply_migrations.

PRAGMA foreign_keys = OFF;

CREATE TABLE deployment_ai_provider_connections__snap AS
SELECT * FROM deployment_ai_provider_connections;

CREATE TABLE deployment_ai_provider_models__snap AS
SELECT * FROM deployment_ai_provider_models;

DROP TABLE IF EXISTS deployment_ai_provider_models;
DROP TABLE IF EXISTS deployment_ai_provider_connections;

CREATE TABLE deployment_ai_provider_connections (
    provider TEXT NOT NULL,
    display_name TEXT NOT NULL,
    base_url TEXT,
    request_timeout REAL NOT NULL,
    probe_timeout REAL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    catalog_refresh_health TEXT,
    catalog_refresh_attempted_at TEXT,
    catalog_refresh_succeeded_at TEXT,
    PRIMARY KEY (provider),
    CHECK (status IN ('active', 'disabled', 'revoked')),
    CHECK (
        catalog_refresh_health IS NULL
        OR catalog_refresh_health IN ('ok', 'stale', 'unavailable')
    )
);

CREATE TABLE deployment_ai_provider_models (
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    display_name TEXT,
    supports_chat INTEGER NOT NULL CHECK (supports_chat IN (0, 1)),
    supports_embedding INTEGER NOT NULL CHECK (supports_embedding IN (0, 1)),
    capability_status TEXT NOT NULL CHECK (
        capability_status IN ('verified', 'unverified')
    ),
    capability_source TEXT,
    verified_at TEXT,
    availability TEXT NOT NULL CHECK (
        availability IN ('available', 'unavailable')
    ),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider, model_id),
    FOREIGN KEY (provider) REFERENCES deployment_ai_provider_connections (provider)
);

CREATE INDEX deployment_ai_provider_models_by_provider
    ON deployment_ai_provider_models (provider);

INSERT INTO deployment_ai_provider_connections (
    provider, display_name, base_url, request_timeout, probe_timeout,
    status, created_at, updated_at,
    catalog_refresh_health, catalog_refresh_attempted_at, catalog_refresh_succeeded_at
)
SELECT
    provider,
    display_name,
    base_url,
    request_timeout,
    probe_timeout,
    status,
    created_at,
    updated_at,
    NULL,
    NULL,
    NULL
FROM deployment_ai_provider_connections__snap;

-- Fail closed: do not trust legacy inferred capability columns.
INSERT INTO deployment_ai_provider_models (
    provider, model_id, display_name,
    supports_chat, supports_embedding, capability_status,
    capability_source, verified_at, availability,
    enabled, created_at, updated_at
)
SELECT
    provider,
    model_id,
    display_name,
    0,
    0,
    'unverified',
    'catalog:legacy',
    NULL,
    'available',
    enabled,
    created_at,
    updated_at
FROM deployment_ai_provider_models__snap;

DROP TABLE deployment_ai_provider_models__snap;
DROP TABLE deployment_ai_provider_connections__snap;

-- Defaults table keeps its rows; flag attention until a successful refresh
-- re-verifies purpose-compatible models. Temporary outages must not clear this.
ALTER TABLE system_ai_defaults ADD COLUMN configuration_requires_attention
    INTEGER NOT NULL DEFAULT 0 CHECK (configuration_requires_attention IN (0, 1));

UPDATE system_ai_defaults
SET configuration_requires_attention = 1
WHERE chat_provider IS NOT NULL
   OR chat_model IS NOT NULL
   OR embedding_provider IS NOT NULL
   OR embedding_model IS NOT NULL;

PRAGMA foreign_keys = ON;
