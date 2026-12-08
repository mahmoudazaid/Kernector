/** Typed BFF client for system-scoped RBAC (#538 / #563). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";

export type SystemPermissionGrant = {
  principal_id: string;
  permission: string;
  scope_kind: "system" | "workspace";
  workspace_id: string | null;
  granted_at: string;
};

export type PermissionSource = {
  type: "fixed_role" | "permission_scheme" | "direct_grant";
  id: string;
  name: string | null;
  scope: Record<string, unknown>;
};

export type EffectivePermission = {
  permission: string;
  sources: PermissionSource[];
};

/** System-scope permission ids from the catalog (grant UI). */
export const SYSTEM_PERMISSION_OPTIONS = [
  "system.users.manage",
  "system.workspaces.manage",
  "system.workspaces.create",
  "system.settings.manage",
  "system.audit.read",
] as const;

export type SystemRbacApiOptions = {
  baseUrl: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

function csrfHeaders(csrfToken: string): Record<string, string> {
  return {
    "Cache-Control": "no-store",
    "X-CSRF-Token": csrfToken,
  };
}

export async function grantSystemPermission(
  csrfToken: string,
  body: { user_id: string; permission: string },
  options: SystemRbacApiOptions,
): Promise<SystemPermissionGrant> {
  const request = options.request ?? apiRequest;
  return request<SystemPermissionGrant>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/rbac/permission-grants",
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body,
  } satisfies ApiRequestOptions);
}

export async function revokeSystemPermission(
  csrfToken: string,
  body: { user_id: string; permission: string },
  options: SystemRbacApiOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<void>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/rbac/permission-grants",
    method: "DELETE",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body,
  } satisfies ApiRequestOptions);
}

export async function listSystemEffectivePermissions(
  userId: string,
  options: SystemRbacApiOptions,
): Promise<EffectivePermission[]> {
  const request = options.request ?? apiRequest;
  return request<EffectivePermission[]>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/rbac/principals/${encodeURIComponent(userId)}/effective-permissions`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}
