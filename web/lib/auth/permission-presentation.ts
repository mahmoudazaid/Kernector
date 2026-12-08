/**
 * User-facing labels for every permission in the backend PERMISSION_CATALOG.
 * Technical keys stay internal (API values only) — never show them in UI.
 */

export type PermissionPresentation = {
  key: string;
  label: string;
  description: string;
};

/**
 * Exhaustive map keyed by catalog permission id.
 * Keep in sync with domain.auth.permissions.PERMISSION_CATALOG.
 */
export const PERMISSION_PRESENTATION: Record<string, PermissionPresentation> = {
  "system.audit.read": {
    key: "system.audit.read",
    label: "View audit log",
    description: "Read system audit events and activity history.",
  },
  "system.settings.manage": {
    key: "system.settings.manage",
    label: "Manage system settings",
    description: "Change system AI and platform settings.",
  },
  "system.users.manage": {
    key: "system.users.manage",
    label: "Manage users and access",
    description: "Create accounts and manage system roles and grants.",
  },
  "system.workspaces.manage": {
    key: "system.workspaces.manage",
    label: "Manage workspaces",
    description: "Administer workspaces across the system.",
  },
  "system.workspaces.create": {
    key: "system.workspaces.create",
    label: "Create workspaces",
    description: "Create new workspaces without administering existing ones.",
  },
  "workspace.memberships.manage": {
    key: "workspace.memberships.manage",
    label: "Manage workspace memberships",
    description: "Add, remove, and change roles for workspace members.",
  },
  "workspace.projects.manage": {
    key: "workspace.projects.manage",
    label: "Manage workspace projects",
    description: "Create and administer projects within a workspace.",
  },
  "workspace.ai_settings.manage": {
    key: "workspace.ai_settings.manage",
    label: "Manage workspace AI settings",
    description: "Configure AI providers and defaults for a workspace.",
  },
  "workspace.connectors.manage": {
    key: "workspace.connectors.manage",
    label: "Manage workspace connectors",
    description: "Configure and mutate Hub connectors such as Jira for a workspace.",
  },
  "project.read": {
    key: "project.read",
    label: "View project content",
    description: "Read documents and project knowledge.",
  },
  "project.write": {
    key: "project.write",
    label: "Edit project content",
    description: "Create and update documents and project knowledge.",
  },
} as const;

/** Catalog order for system-scope grants shown in admin UI. */
export const SYSTEM_PERMISSION_CATALOG = [
  "system.audit.read",
  "system.settings.manage",
  "system.users.manage",
  "system.workspaces.manage",
  "system.workspaces.create",
] as const;

/** Full catalog keys expected by the backend (exhaustive presentation check). */
export const PERMISSION_CATALOG_KEYS = [
  "system.users.manage",
  "system.workspaces.manage",
  "system.workspaces.create",
  "system.settings.manage",
  "system.audit.read",
  "workspace.memberships.manage",
  "workspace.projects.manage",
  "workspace.ai_settings.manage",
  "workspace.connectors.manage",
  "project.read",
  "project.write",
] as const;

export function permissionPresentation(
  key: string,
): PermissionPresentation | undefined {
  return PERMISSION_PRESENTATION[key];
}

export function permissionLabel(key: string): string {
  const entry = PERMISSION_PRESENTATION[key];
  if (!entry) {
    throw new Error(`Missing permission presentation for ${key}`);
  }
  return entry.label;
}

export function permissionDescription(key: string): string {
  const entry = PERMISSION_PRESENTATION[key];
  if (!entry) {
    throw new Error(`Missing permission presentation for ${key}`);
  }
  return entry.description;
}

export function systemPermissionCatalogEntries(): PermissionPresentation[] {
  return SYSTEM_PERMISSION_CATALOG.map((key) => {
    const entry = PERMISSION_PRESENTATION[key];
    if (!entry) {
      throw new Error(`Missing permission presentation for ${key}`);
    }
    return entry;
  });
}
