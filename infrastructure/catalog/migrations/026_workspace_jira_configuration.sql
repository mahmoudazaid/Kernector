-- Per-workspace Hub Jira configuration (#567 / #496 Story A).
-- Transaction control is owned by apply_migrations.
-- One row per workspace_id (PRIMARY KEY).
-- No catalog workspace FK: sibling Jira tables also key by workspace_id text
-- only; deleting a workspace must remove this row via the same application /
-- store cascade used for jira_dc_credentials / jira oauth grants.

CREATE TABLE workspace_jira_configuration (
    workspace_id TEXT NOT NULL COLLATE BINARY,
    edition TEXT COLLATE BINARY,
    base_url TEXT COLLATE BINARY,
    url_provenance TEXT COLLATE BINARY,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id),
    CHECK (edition IS NULL OR edition IN ('cloud', 'data_center')),
    CHECK (
        (
            (edition IS NULL OR edition = 'cloud')
            AND base_url IS NULL
            AND url_provenance IS NULL
        )
        OR (
            edition = 'data_center'
            AND base_url IS NOT NULL
            AND length(trim(base_url)) > 0
        )
    ),
    CHECK (
        url_provenance IS NULL
        OR url_provenance IN (
            'hub_admin',
            'env_backfill',
            'legacy_http_grandfathered'
        )
    ),
    CHECK (
        url_provenance IS NULL
        OR url_provenance <> 'legacy_http_grandfathered'
        OR lower(base_url) LIKE 'http://%'
    ),
    CHECK (version >= 0)
);
