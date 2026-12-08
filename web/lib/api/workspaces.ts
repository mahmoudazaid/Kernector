/** Typed BFF client for workspace list, create, and selection (#457, #583). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";

export type WorkspaceLifecycle = "active" | "archived";

export type WorkspaceListItem = {
  id: string;
  name: string;
  lifecycle: WorkspaceLifecycle;
  role: string | null;
  available_actions: string[];
};

export type WorkspaceListResponse = {
  available_actions: string[];
  workspaces: WorkspaceListItem[];
};

export type WorkspaceSelectionResponse = {
  workspace_id: string;
};

export type WorkspaceCreateResponse = {
  id: string;
  name: string;
  lifecycle: WorkspaceLifecycle;
  created_by_user_id: string;
};

export type WorkspacesApiOptions = {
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

export async function listWorkspaces(
  options: WorkspacesApiOptions,
): Promise<WorkspaceListResponse> {
  const request = options.request ?? apiRequest;
  return request<WorkspaceListResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/workspaces",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function createWorkspace(
  csrfToken: string,
  body: { workspace_id: string; name: string },
  options: WorkspacesApiOptions,
): Promise<WorkspaceCreateResponse> {
  const request = options.request ?? apiRequest;
  return request<WorkspaceCreateResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/workspaces",
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: {
      workspace_id: body.workspace_id,
      name: body.name,
    },
  } satisfies ApiRequestOptions);
}

export async function selectWorkspace(
  csrfToken: string,
  workspaceId: string,
  options: WorkspacesApiOptions,
): Promise<WorkspaceSelectionResponse> {
  const request = options.request ?? apiRequest;
  return request<WorkspaceSelectionResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/me/workspace",
    method: "PUT",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: { workspace_id: workspaceId },
  } satisfies ApiRequestOptions);
}
