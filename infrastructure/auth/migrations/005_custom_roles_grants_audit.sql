-- Custom roles, principal assignments, direct grants, RBAC audit (#538).

CREATE TABLE IF NOT EXISTS auth_custom_roles (
    role_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
    name TEXT NOT NULL COLLATE BINARY,
    scope_kind TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT COLLATE BINARY,
    scope_key TEXT NOT NULL COLLATE BINARY,
    permissions_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (scope_kind IN ('system', 'workspace')),
    CHECK (
        (scope_kind = 'system' AND workspace_id IS NULL AND scope_key = '')
        OR (
            scope_kind = 'workspace'
            AND workspace_id IS NOT NULL
            AND scope_key = workspace_id
        )
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_auth_custom_roles_scope_name
    ON auth_custom_roles (scope_kind, scope_key, name);

CREATE TABLE IF NOT EXISTS auth_custom_role_assignments (
    role_id TEXT NOT NULL COLLATE BINARY,
    principal_id TEXT NOT NULL COLLATE BINARY,
    scope_kind TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT COLLATE BINARY,
    scope_key TEXT NOT NULL COLLATE BINARY,
    assigned_at TEXT NOT NULL,
    PRIMARY KEY (role_id, principal_id),
    FOREIGN KEY (role_id) REFERENCES auth_custom_roles (role_id),
    FOREIGN KEY (principal_id) REFERENCES auth_users (user_id),
    CHECK (scope_kind IN ('system', 'workspace')),
    CHECK (
        (scope_kind = 'system' AND workspace_id IS NULL AND scope_key = '')
        OR (
            scope_kind = 'workspace'
            AND workspace_id IS NOT NULL
            AND scope_key = workspace_id
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_auth_custom_role_assignments_principal
    ON auth_custom_role_assignments (principal_id);

CREATE TABLE IF NOT EXISTS auth_permission_grants (
    principal_id TEXT NOT NULL COLLATE BINARY,
    permission TEXT NOT NULL COLLATE BINARY,
    scope_kind TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT COLLATE BINARY,
    scope_key TEXT NOT NULL COLLATE BINARY,
    granted_at TEXT NOT NULL,
    PRIMARY KEY (principal_id, permission, scope_kind, scope_key),
    FOREIGN KEY (principal_id) REFERENCES auth_users (user_id),
    CHECK (scope_kind IN ('system', 'workspace')),
    CHECK (
        (scope_kind = 'system' AND workspace_id IS NULL AND scope_key = '')
        OR (
            scope_kind = 'workspace'
            AND workspace_id IS NOT NULL
            AND scope_key = workspace_id
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_auth_permission_grants_principal
    ON auth_permission_grants (principal_id);

CREATE TABLE IF NOT EXISTS auth_rbac_audit (
    event_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    actor_principal_id TEXT NOT NULL COLLATE BINARY,
    action TEXT NOT NULL COLLATE BINARY,
    resource_type TEXT NOT NULL COLLATE BINARY,
    resource_id TEXT NOT NULL COLLATE BINARY,
    target_principal_id TEXT COLLATE BINARY,
    scope_kind TEXT NOT NULL COLLATE BINARY,
    workspace_id TEXT COLLATE BINARY,
    snapshot_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auth_rbac_audit_occurred
    ON auth_rbac_audit (occurred_at);
