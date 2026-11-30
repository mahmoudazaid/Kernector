-- Workspace-bound Drive folder/file selection for one shared connection.

CREATE TABLE IF NOT EXISTS workspace_drive_selections (
    workspace_id TEXT NOT NULL COLLATE BINARY,
    connection_id TEXT NOT NULL COLLATE BINARY,
    last_synced_at TEXT,
    last_sync_new INTEGER,
    last_sync_updated INTEGER,
    last_sync_unchanged INTEGER,
    last_sync_failed INTEGER,
    PRIMARY KEY (workspace_id, connection_id)
);

CREATE TABLE IF NOT EXISTS workspace_drive_selection_items (
    workspace_id TEXT NOT NULL COLLATE BINARY,
    connection_id TEXT NOT NULL COLLATE BINARY,
    selection_kind TEXT NOT NULL CHECK (selection_kind IN ('folder', 'file')),
    item_id TEXT NOT NULL COLLATE BINARY,
    item_name TEXT NOT NULL,
    PRIMARY KEY (workspace_id, connection_id, selection_kind, item_id)
);
