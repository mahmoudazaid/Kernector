-- System admin roles and user account status (#456).

ALTER TABLE auth_users ADD COLUMN status TEXT NOT NULL DEFAULT 'active';

CREATE TABLE IF NOT EXISTS auth_system_roles (
    user_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
    role TEXT NOT NULL COLLATE BINARY,
    status TEXT NOT NULL COLLATE BINARY,
    granted_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES auth_users (user_id)
);

CREATE INDEX IF NOT EXISTS idx_auth_system_roles_role_status
    ON auth_system_roles (role, status);
