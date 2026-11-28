-- Durable connector document identity map. Transaction control is owned by apply_migrations.
CREATE TABLE source_identities (
  workspace_id TEXT NOT NULL,
  source_type TEXT NOT NULL,
  source_id TEXT NOT NULL,
  connector_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  external_id TEXT,
  locator TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('active', 'removed')),
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  removed_at TEXT,
  PRIMARY KEY (workspace_id, source_type, source_id)
);
CREATE UNIQUE INDEX source_identities_external
  ON source_identities (workspace_id, connector_id, external_id)
  WHERE external_id IS NOT NULL;
CREATE UNIQUE INDEX source_identities_locator
  ON source_identities (workspace_id, connector_id, scope, locator)
  WHERE state = 'active' AND external_id IS NULL;
