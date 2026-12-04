-- Expand custom-role assignments to direct grants, then drop custom-role tables (#563).
-- Catalog filter matches domain PERMISSION_CATALOG. Scope-compatible:
--   system → any catalog permission
--   workspace → workspace.* / project.* only
-- Malformed permissions_json fails via json_each (no silent skip).

INSERT OR IGNORE INTO auth_permission_grants (
    principal_id, permission, scope_kind, workspace_id, scope_key, granted_at
)
SELECT
    a.principal_id,
    je.value AS permission,
    a.scope_kind,
    a.workspace_id,
    a.scope_key,
    a.assigned_at
FROM auth_custom_role_assignments AS a
JOIN auth_custom_roles AS r ON r.role_id = a.role_id
JOIN json_each(r.permissions_json) AS je
WHERE je.value IN (
    'system.users.manage',
    'system.workspaces.manage',
    'system.settings.manage',
    'system.audit.read',
    'workspace.memberships.manage',
    'workspace.projects.manage',
    'workspace.ai_settings.manage',
    'project.read',
    'project.write'
)
AND (
    a.scope_kind = 'system'
    OR (
        a.scope_kind = 'workspace'
        AND (
            je.value LIKE 'workspace.%'
            OR je.value LIKE 'project.%'
        )
    )
);

INSERT INTO auth_rbac_audit (
    event_id,
    occurred_at,
    actor_principal_id,
    action,
    resource_type,
    resource_id,
    target_principal_id,
    scope_kind,
    workspace_id,
    snapshot_json
)
SELECT
    'aud_' || lower(hex(randomblob(16))),
    strftime('%Y-%m-%dT%H:%M:%f', 'now') || '+00:00',
    'system:migration_008',
    'custom_role.migrate_to_grants',
    'custom_role',
    a.role_id,
    a.principal_id,
    a.scope_kind,
    a.workspace_id,
    json_object(
        'role_id', a.role_id,
        'principal_id', a.principal_id,
        'scope_kind', a.scope_kind,
        'workspace_id', a.workspace_id
    )
FROM auth_custom_role_assignments AS a;

DROP TABLE auth_custom_role_assignments;
DROP TABLE auth_custom_roles;
