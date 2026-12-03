/** Typed BFF client for admin local users (#454). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";

export type AdminUserStatus = "active" | "disabled";

export type AdminUser = {
  user_id: string;
  username: string;
  status: AdminUserStatus;
  created_at: string;
  updated_at: string;
};

export type AdminUsersApiOptions = {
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

export async function listAdminUsers(
  options: AdminUsersApiOptions,
): Promise<AdminUser[]> {
  const request = options.request ?? apiRequest;
  return request<AdminUser[]>({
    baseUrl: options.baseUrl,
    path: "/api/v1/admin/users",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function createAdminUser(
  csrfToken: string,
  body: { username: string; password: string },
  options: AdminUsersApiOptions,
): Promise<AdminUser> {
  const request = options.request ?? apiRequest;
  return request<AdminUser>({
    baseUrl: options.baseUrl,
    path: "/api/v1/admin/users",
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: {
      username: body.username.trim(),
      password: body.password,
    },
  } satisfies ApiRequestOptions);
}

export async function disableAdminUser(
  csrfToken: string,
  userId: string,
  options: AdminUsersApiOptions,
): Promise<AdminUser> {
  const request = options.request ?? apiRequest;
  return request<AdminUser>({
    baseUrl: options.baseUrl,
    path: `/api/v1/admin/users/${encodeURIComponent(userId)}/disable`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
  } satisfies ApiRequestOptions);
}

export async function reactivateAdminUser(
  csrfToken: string,
  userId: string,
  options: AdminUsersApiOptions,
): Promise<AdminUser> {
  const request = options.request ?? apiRequest;
  return request<AdminUser>({
    baseUrl: options.baseUrl,
    path: `/api/v1/admin/users/${encodeURIComponent(userId)}/reactivate`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
  } satisfies ApiRequestOptions);
}

export async function resetAdminUserPassword(
  csrfToken: string,
  userId: string,
  password: string,
  options: AdminUsersApiOptions,
): Promise<AdminUser> {
  const request = options.request ?? apiRequest;
  return request<AdminUser>({
    baseUrl: options.baseUrl,
    path: `/api/v1/admin/users/${encodeURIComponent(userId)}/password`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: { password },
  } satisfies ApiRequestOptions);
}
