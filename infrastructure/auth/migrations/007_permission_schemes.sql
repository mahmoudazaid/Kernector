-- Permission schemes, bindings, and per-workspace active scheme (#563).
-- Auth DB has no workspaces table; workspace_id strings map via
-- auth_workspace_active_schemes (PK workspace_id).

CREATE TABLE IF NOT EXISTS auth_permission_schemes (
    scheme_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
    name TEXT NOT NULL COLLATE BINARY,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_permission_scheme_bindings (
    scheme_id TEXT NOT NULL COLLATE BINARY,
    role_key TEXT NOT NULL COLLATE BINARY,
    permission TEXT NOT NULL COLLATE BINARY,
    PRIMARY KEY (scheme_id, role_key, permission),
    FOREIGN KEY (scheme_id) REFERENCES auth_permission_schemes (scheme_id),
    CHECK (role_key IN ('workspace_admin', 'member', 'viewer'))
);

CREATE TABLE IF NOT EXISTS auth_workspace_active_schemes (
    workspace_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
    scheme_id TEXT NOT NULL COLLATE BINARY,
    FOREIGN KEY (scheme_id) REFERENCES auth_permission_schemes (scheme_id)
);

INSERT INTO auth_permission_schemes (scheme_id, name, created_at)
VALUES (
    'scheme_default_v1',
    'Default workspace scheme',
    '2026-01-01T00:00:00+00:00'
);

INSERT INTO auth_permission_scheme_bindings (scheme_id, role_key, permission) VALUES
    ('scheme_default_v1', 'workspace_admin', 'workspace.memberships.manage'),
    ('scheme_default_v1', 'workspace_admin', 'workspace.projects.manage'),
    ('scheme_default_v1', 'workspace_admin', 'workspace.ai_settings.manage'),
    ('scheme_default_v1', 'workspace_admin', 'project.read'),
    ('scheme_default_v1', 'workspace_admin', 'project.write'),
    ('scheme_default_v1', 'member', 'project.read'),
    ('scheme_default_v1', 'member', 'project.write'),
    ('scheme_default_v1', 'viewer', 'project.read');

-- Backfill active scheme for every workspace_id known to auth.
INSERT OR IGNORE INTO auth_workspace_active_schemes (workspace_id, scheme_id)
SELECT DISTINCT workspace_id, 'scheme_default_v1'
FROM (
    SELECT workspace_id FROM auth_workspace_memberships
    UNION
    SELECT workspace_id FROM auth_project_grants
    UNION
    SELECT workspace_id FROM auth_permission_grants
    WHERE scope_kind = 'workspace' AND workspace_id IS NOT NULL
    UNION
    SELECT workspace_id FROM auth_custom_roles
    WHERE scope_kind = 'workspace' AND workspace_id IS NOT NULL
    UNION
    SELECT workspace_id FROM auth_custom_role_assignments
    WHERE scope_kind = 'workspace' AND workspace_id IS NOT NULL
);
