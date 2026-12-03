/** Typed BFF client for system-scoped RBAC (#538 / #454). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";

export type SystemCustomRole = {
  role_id: string;
  name: string;
  scope_kind: "system" | "workspace";
  workspace_id: string | null;
  permissions: string[];
  created_at: string;
  updated_at: string;
};

export type SystemPermissionGrant = {
  principal_id: string;
  permission: string;
  scope_kind: "system" | "workspace";
  workspace_id: string | null;
  granted_at: string;
};

export type PermissionSource = {
  type: "fixed_role" | "custom_role" | "direct_grant";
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

export async function listSystemCustomRoles(
  options: SystemRbacApiOptions,
): Promise<SystemCustomRole[]> {
  const request = options.request ?? apiRequest;
  return request<SystemCustomRole[]>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/rbac/custom-roles",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function createSystemCustomRole(
  csrfToken: string,
  body: { name: string; permissions: string[] },
  options: SystemRbacApiOptions,
): Promise<SystemCustomRole> {
  const request = options.request ?? apiRequest;
  return request<SystemCustomRole>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/rbac/custom-roles",
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body,
  } satisfies ApiRequestOptions);
}

export async function updateSystemCustomRole(
  csrfToken: string,
  roleId: string,
  body: { name?: string; permissions?: string[] },
  options: SystemRbacApiOptions,
): Promise<SystemCustomRole> {
  const request = options.request ?? apiRequest;
  return request<SystemCustomRole>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/rbac/custom-roles/${encodeURIComponent(roleId)}`,
    method: "PATCH",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body,
  } satisfies ApiRequestOptions);
}

export async function deleteSystemCustomRole(
  csrfToken: string,
  roleId: string,
  options: SystemRbacApiOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<void>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/rbac/custom-roles/${encodeURIComponent(roleId)}`,
    method: "DELETE",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
  } satisfies ApiRequestOptions);
}

export type SystemRoleAssignment = {
  user_id: string;
  username: string;
  assigned_at: string;
};

export async function listSystemCustomRoleAssignments(
  roleId: string,
  options: SystemRbacApiOptions,
): Promise<SystemRoleAssignment[]> {
  const request = options.request ?? apiRequest;
  return request<SystemRoleAssignment[]>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/rbac/custom-roles/${encodeURIComponent(roleId)}/assignments`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function assignSystemCustomRole(
  csrfToken: string,
  roleId: string,
  userId: string,
  options: SystemRbacApiOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<void>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/rbac/custom-roles/${encodeURIComponent(roleId)}/assignments`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: { user_id: userId },
  } satisfies ApiRequestOptions);
}

export async function unassignSystemCustomRole(
  csrfToken: string,
  roleId: string,
  userId: string,
  options: SystemRbacApiOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<void>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/rbac/custom-roles/${encodeURIComponent(roleId)}/assignments/${encodeURIComponent(userId)}`,
    method: "DELETE",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
  } satisfies ApiRequestOptions);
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
