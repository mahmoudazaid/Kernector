-- One-shot env → Hub Jira workspace config backfill marker (#567).
-- Transaction control is owned by apply_migrations.
-- Singleton row id=1; completed=1 means the oneshot has finished and must not
-- seed again (including for workspaces created after the marker).

CREATE TABLE workspace_jira_backfill_state (
    id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
    completed INTEGER NOT NULL CHECK (completed IN (0, 1)),
    completed_at TEXT,
    updated_at TEXT NOT NULL
);
