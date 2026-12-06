-- Grant workspace.connectors.manage to default-scheme workspace_admin (#567).
INSERT OR IGNORE INTO auth_permission_scheme_bindings (
    scheme_id,
    role_key,
    permission
) VALUES (
    'scheme_default_v1',
    'workspace_admin',
    'workspace.connectors.manage'
);
