-- #527 (022 after capability_status 021): connection lifecycle active|disabled|revoked, model enabled/updated_at,
-- and forward seed from system_ai_configuration (#520). Forward-only.
-- Transaction control is owned by apply_migrations.
-- deployment_ai_credentials are never rewritten.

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
    PRIMARY KEY (provider),
    CHECK (status IN ('active', 'disabled', 'revoked')),
    CHECK (provider IN ('openrouter', 'ollama'))
);

CREATE TABLE deployment_ai_provider_models (
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    display_name TEXT,
    supports_chat INTEGER NOT NULL DEFAULT 1 CHECK (supports_chat IN (0, 1)),
    supports_embedding INTEGER NOT NULL DEFAULT 0 CHECK (supports_embedding IN (0, 1)),
    capability_status TEXT NOT NULL DEFAULT 'unverified',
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
    status, created_at, updated_at
)
SELECT
    provider,
    display_name,
    base_url,
    request_timeout,
    probe_timeout,
    CASE status WHEN 'configured' THEN 'active' ELSE status END,
    created_at,
    updated_at
FROM deployment_ai_provider_connections__snap;

INSERT INTO deployment_ai_provider_models (
    provider, model_id, display_name, supports_chat, supports_embedding,
    capability_status, enabled, created_at, updated_at
)
SELECT
    provider,
    model_id,
    display_name,
    supports_chat,
    supports_embedding,
    COALESCE(capability_status, 'unverified'),
    1,
    created_at,
    created_at
FROM deployment_ai_provider_models__snap;

DROP TABLE deployment_ai_provider_models__snap;
DROP TABLE deployment_ai_provider_connections__snap;

PRAGMA foreign_keys = ON;

-- Fail closed on invalid legacy allowlist JSON (CHECK abort; no RAISE outside triggers).
CREATE TABLE deployment_ai_registry_json_guard (
    ok INTEGER NOT NULL CHECK (ok = 1)
);
INSERT INTO deployment_ai_registry_json_guard (ok)
SELECT CASE
    WHEN EXISTS (
        SELECT 1 FROM system_ai_configuration
        WHERE allowed_chat_models_json IS NOT NULL
          AND NOT json_valid(allowed_chat_models_json)
    )
    THEN 0
    ELSE 1
END;
DROP TABLE deployment_ai_registry_json_guard;

-- Seed OpenRouter connection from #520 primary_provider when missing.
INSERT INTO deployment_ai_provider_connections (
    provider, display_name, base_url, request_timeout, probe_timeout,
    status, created_at, updated_at
)
SELECT
    'openrouter',
    'OpenRouter',
    COALESCE(NULLIF(TRIM(c.provider_base_url), ''), 'https://openrouter.ai/api/v1'),
    c.provider_timeout,
    NULL,
    'active',
    c.created_at,
    c.updated_at
FROM system_ai_configuration AS c
WHERE c.id = 1
  AND c.primary_provider = 'openrouter'
  AND NOT EXISTS (
      SELECT 1 FROM deployment_ai_provider_connections WHERE provider = 'openrouter'
  );

-- Seed Ollama connection from #520 ollama_* fields when missing.
INSERT INTO deployment_ai_provider_connections (
    provider, display_name, base_url, request_timeout, probe_timeout,
    status, created_at, updated_at
)
SELECT
    'ollama',
    'Ollama',
    COALESCE(NULLIF(TRIM(c.ollama_base_url), ''), 'http://localhost:11434'),
    COALESCE(c.ollama_timeout, c.provider_timeout),
    c.ollama_probe_timeout,
    'active',
    c.created_at,
    c.updated_at
FROM system_ai_configuration AS c
WHERE c.id = 1
  AND (
      (c.ollama_base_url IS NOT NULL AND TRIM(c.ollama_base_url) != '')
      OR (c.ollama_default_model IS NOT NULL AND TRIM(c.ollama_default_model) != '')
      OR c.primary_provider = 'ollama'
  )
  AND NOT EXISTS (
      SELECT 1 FROM deployment_ai_provider_connections WHERE provider = 'ollama'
  );

-- Allowed chat models belong to primary_provider only (never infer from prefixes).
INSERT OR IGNORE INTO deployment_ai_provider_models (
    provider, model_id, display_name, supports_chat, supports_embedding,
    capability_status, enabled, created_at, updated_at
)
SELECT
    c.primary_provider,
    TRIM(j.value),
    NULL,
    1,
    0,
    'unverified',
    1,
    c.created_at,
    c.updated_at
FROM system_ai_configuration AS c,
     json_each(c.allowed_chat_models_json) AS j
WHERE c.id = 1
  AND c.primary_provider IN ('openrouter', 'ollama')
  AND json_valid(c.allowed_chat_models_json)
  AND TRIM(j.value) != ''
  AND EXISTS (
      SELECT 1 FROM deployment_ai_provider_connections p
      WHERE p.provider = c.primary_provider
  );

-- default_chat_model under primary_provider.
INSERT OR IGNORE INTO deployment_ai_provider_models (
    provider, model_id, display_name, supports_chat, supports_embedding,
    capability_status, enabled, created_at, updated_at
)
SELECT
    c.primary_provider,
    TRIM(c.default_chat_model),
    NULL,
    1,
    0,
    'unverified',
    1,
    c.created_at,
    c.updated_at
FROM system_ai_configuration AS c
WHERE c.id = 1
  AND c.primary_provider IN ('openrouter', 'ollama')
  AND TRIM(c.default_chat_model) != ''
  AND EXISTS (
      SELECT 1 FROM deployment_ai_provider_connections p
      WHERE p.provider = c.primary_provider
  );

-- Mark proven chat support when a chat model already exists under primary.
UPDATE deployment_ai_provider_models
SET supports_chat = 1,
    updated_at = (
        SELECT updated_at FROM system_ai_configuration WHERE id = 1
    )
WHERE provider = (
        SELECT primary_provider FROM system_ai_configuration WHERE id = 1
    )
  AND model_id IN (
        SELECT TRIM(j.value)
        FROM system_ai_configuration AS c,
             json_each(c.allowed_chat_models_json) AS j
        WHERE c.id = 1 AND json_valid(c.allowed_chat_models_json)
        UNION
        SELECT TRIM(default_chat_model)
        FROM system_ai_configuration
        WHERE id = 1 AND TRIM(default_chat_model) != ''
    );

-- Ollama default model under Ollama only.
INSERT OR IGNORE INTO deployment_ai_provider_models (
    provider, model_id, display_name, supports_chat, supports_embedding,
    capability_status, enabled, created_at, updated_at
)
SELECT
    'ollama',
    TRIM(c.ollama_default_model),
    NULL,
    1,
    0,
    'unverified',
    1,
    c.created_at,
    c.updated_at
FROM system_ai_configuration AS c
WHERE c.id = 1
  AND c.ollama_default_model IS NOT NULL
  AND TRIM(c.ollama_default_model) != ''
  AND EXISTS (
      SELECT 1 FROM deployment_ai_provider_connections WHERE provider = 'ollama'
  );

-- Embedding model: only when #520 evidence is unambiguous (primary openrouter).
INSERT OR IGNORE INTO deployment_ai_provider_models (
    provider, model_id, display_name, supports_chat, supports_embedding,
    capability_status, enabled, created_at, updated_at
)
SELECT
    'openrouter',
    TRIM(c.embedding_model),
    NULL,
    0,
    1,
    'unverified',
    1,
    c.created_at,
    c.updated_at
FROM system_ai_configuration AS c
WHERE c.id = 1
  AND c.primary_provider = 'openrouter'
  AND TRIM(c.embedding_model) != ''
  AND EXISTS (
      SELECT 1 FROM deployment_ai_provider_connections WHERE provider = 'openrouter'
  );

-- If embedding model already existed as chat-only, mark proven embedding support.
UPDATE deployment_ai_provider_models
SET supports_embedding = 1,
    updated_at = (
        SELECT updated_at FROM system_ai_configuration WHERE id = 1
    )
WHERE provider = 'openrouter'
  AND model_id = (
      SELECT TRIM(embedding_model) FROM system_ai_configuration WHERE id = 1
  )
  AND EXISTS (
      SELECT 1 FROM system_ai_configuration
      WHERE id = 1 AND primary_provider = 'openrouter' AND TRIM(embedding_model) != ''
  );

-- Seed defaults only when absent and ownership is unambiguous.
INSERT INTO system_ai_defaults (
    id, chat_provider, chat_model, embedding_provider, embedding_model,
    created_at, updated_at
)
SELECT
    1,
    c.primary_provider,
    TRIM(c.default_chat_model),
    CASE
        WHEN c.primary_provider = 'openrouter' AND TRIM(c.embedding_model) != ''
        THEN 'openrouter'
        ELSE NULL
    END,
    CASE
        WHEN c.primary_provider = 'openrouter' AND TRIM(c.embedding_model) != ''
        THEN TRIM(c.embedding_model)
        ELSE NULL
    END,
    c.created_at,
    c.updated_at
FROM system_ai_configuration AS c
WHERE c.id = 1
  AND c.primary_provider IN ('openrouter', 'ollama')
  AND TRIM(c.default_chat_model) != ''
  AND EXISTS (
      SELECT 1 FROM deployment_ai_provider_connections p
      WHERE p.provider = c.primary_provider AND p.status = 'active'
  )
  AND EXISTS (
      SELECT 1 FROM deployment_ai_provider_models m
      WHERE m.provider = c.primary_provider
        AND m.model_id = TRIM(c.default_chat_model)
        AND m.enabled = 1
  )
  AND NOT EXISTS (SELECT 1 FROM system_ai_defaults WHERE id = 1);
