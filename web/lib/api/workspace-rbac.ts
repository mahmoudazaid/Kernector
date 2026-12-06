/** Typed BFF client for workspace-scoped RBAC (#567 / #563). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";
import type { EffectivePermission } from "@/lib/api/system-rbac";

export type WorkspaceRbacApiOptions = {
  baseUrl: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

export async function listWorkspaceEffectivePermissions(
  userId: string,
  options: WorkspaceRbacApiOptions,
): Promise<EffectivePermission[]> {
  const request = options.request ?? apiRequest;
  return request<EffectivePermission[]>({
    baseUrl: options.baseUrl,
    path: `/api/v1/workspace/rbac/principals/${encodeURIComponent(userId)}/effective-permissions`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export function hasWorkspacePermission(
  effective: EffectivePermission[],
  permission: string,
): boolean {
  return effective.some((entry) => entry.permission === permission);
}
