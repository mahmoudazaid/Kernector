/** System Admin Jira OAuth application settings BFF client (#570). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";

export type JiraOAuthAppEdition = "cloud" | "data_center";

export type JiraOAuthCredentialStatus =
  | "missing"
  | "active"
  | "disabled"
  | "revoked";

export type JiraOAuthAppCard = {
  edition: JiraOAuthAppEdition;
  client_id: string | null;
  redirect_uri: string | null;
  frontend_redirect: string | null;
  credential_status: JiraOAuthCredentialStatus;
  credential_key_hint: string | null;
  complete: boolean;
  updated_at: string | null;
};

export type UpsertJiraOAuthAppInput = {
  client_id: string;
  redirect_uri: string;
  frontend_redirect: string;
  client_secret?: string;
};

export type SystemJiraOAuthApiOptions = {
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

function opts(
  options: SystemJiraOAuthApiOptions,
): Pick<ApiRequestOptions, "baseUrl" | "signal" | "timeoutMs"> {
  return {
    baseUrl: options.baseUrl,
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  };
}

export async function listJiraOAuthApps(
  options: SystemJiraOAuthApiOptions,
): Promise<JiraOAuthAppCard[]> {
  const request = options.request ?? apiRequest;
  return request<JiraOAuthAppCard[]>({
    ...opts(options),
    path: "/api/v1/system/jira/oauth-apps",
    method: "GET",
    headers: { "Cache-Control": "no-store" },
  });
}

export async function upsertJiraOAuthApp(
  edition: JiraOAuthAppEdition,
  body: UpsertJiraOAuthAppInput,
  csrfToken: string,
  options: SystemJiraOAuthApiOptions,
): Promise<JiraOAuthAppCard> {
  const request = options.request ?? apiRequest;
  const payload: Record<string, unknown> = {
    client_id: body.client_id,
    redirect_uri: body.redirect_uri,
    frontend_redirect: body.frontend_redirect,
  };
  if (body.client_secret !== undefined && body.client_secret !== "") {
    payload.client_secret = body.client_secret;
  }
  return request<JiraOAuthAppCard>({
    ...opts(options),
    path: `/api/v1/system/jira/oauth-apps/${edition}`,
    method: "PUT",
    body: payload,
    headers: csrfHeaders(csrfToken),
  });
}

export async function rotateJiraOAuthSecret(
  edition: JiraOAuthAppEdition,
  clientSecret: string,
  csrfToken: string,
  options: SystemJiraOAuthApiOptions,
): Promise<JiraOAuthAppCard> {
  const request = options.request ?? apiRequest;
  return request<JiraOAuthAppCard>({
    ...opts(options),
    path: `/api/v1/system/jira/oauth-apps/${edition}/rotate-secret`,
    method: "POST",
    body: { client_secret: clientSecret },
    headers: csrfHeaders(csrfToken),
  });
}
