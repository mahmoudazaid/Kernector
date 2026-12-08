-- Optional deployment Judge defaults for System AI (#576).
-- Nullable columns with no backfill; existing rows stay unset until an admin saves.
-- Transaction control is owned by apply_migrations.

ALTER TABLE system_ai_defaults ADD COLUMN judge_provider TEXT COLLATE BINARY;
ALTER TABLE system_ai_defaults ADD COLUMN judge_model TEXT COLLATE BINARY;
