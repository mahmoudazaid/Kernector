/** Same-origin BFF client for Workspace AI Settings (#465). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";
import type { components } from "@/lib/api/generated/schema";

export type ProviderSettingsResponse =
  components["schemas"]["ProviderSettingsResponse"];
export type CredentialMetadataResponse =
  components["schemas"]["CredentialMetadataResponse"];
export type CredentialTestResponse =
  components["schemas"]["CredentialTestResponse"];
export type PurposeProfileResponse =
  components["schemas"]["PurposeProfileResponse"];
export type CredentialSecretBody =
  components["schemas"]["CredentialSecretBody"];
export type PurposeProfileBody = components["schemas"]["PurposeProfileBody"];

export type WorkspaceAiApiOptions = {
  /** Same-origin BFF base (empty string) or absolute origin for tests. */
  baseUrl?: string;
  signal?: AbortSignal;
  request?: typeof apiRequest;
};

const BFF = "";

function opts(options: WorkspaceAiApiOptions = {}): {
  baseUrl: string;
  request: typeof apiRequest;
  signal?: AbortSignal;
} {
  return {
    baseUrl: options.baseUrl ?? BFF,
    request: options.request ?? apiRequest,
    signal: options.signal,
  };
}

export async function listAiProviders(
  options: WorkspaceAiApiOptions = {},
): Promise<ProviderSettingsResponse[]> {
  const { baseUrl, request, signal } = opts(options);
  return request<ProviderSettingsResponse[]>({
    baseUrl,
    path: "/api/v1/workspace/ai/providers",
    method: "GET",
    signal,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function listAiCredentials(
  options: WorkspaceAiApiOptions = {},
): Promise<CredentialMetadataResponse[]> {
  const { baseUrl, request, signal } = opts(options);
  return request<CredentialMetadataResponse[]>({
    baseUrl,
    path: "/api/v1/workspace/ai/credentials",
    method: "GET",
    signal,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function createAiCredential(
  provider: string,
  secret: string,
  csrfToken: string,
  options: WorkspaceAiApiOptions = {},
): Promise<CredentialMetadataResponse> {
  const { baseUrl, request, signal } = opts(options);
  return request<CredentialMetadataResponse>({
    baseUrl,
    path: `/api/v1/workspace/ai/credentials/${encodeURIComponent(provider)}`,
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    body: { secret } satisfies CredentialSecretBody,
    signal,
  } satisfies ApiRequestOptions);
}

export async function rotateAiCredential(
  provider: string,
  secret: string,
  csrfToken: string,
  options: WorkspaceAiApiOptions = {},
): Promise<CredentialMetadataResponse> {
  const { baseUrl, request, signal } = opts(options);
  return request<CredentialMetadataResponse>({
    baseUrl,
    path: `/api/v1/workspace/ai/credentials/${encodeURIComponent(provider)}/rotate`,
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    body: { secret } satisfies CredentialSecretBody,
    signal,
  } satisfies ApiRequestOptions);
}

export async function disableAiCredential(
  provider: string,
  csrfToken: string,
  options: WorkspaceAiApiOptions = {},
): Promise<CredentialMetadataResponse> {
  const { baseUrl, request, signal } = opts(options);
  return request<CredentialMetadataResponse>({
    baseUrl,
    path: `/api/v1/workspace/ai/credentials/${encodeURIComponent(provider)}/disable`,
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    signal,
  } satisfies ApiRequestOptions);
}

export async function revokeAiCredential(
  provider: string,
  csrfToken: string,
  options: WorkspaceAiApiOptions = {},
): Promise<CredentialMetadataResponse> {
  const { baseUrl, request, signal } = opts(options);
  return request<CredentialMetadataResponse>({
    baseUrl,
    path: `/api/v1/workspace/ai/credentials/${encodeURIComponent(provider)}/revoke`,
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    signal,
  } satisfies ApiRequestOptions);
}

export async function testAiCredential(
  provider: string,
  csrfToken: string,
  options: WorkspaceAiApiOptions = {},
): Promise<CredentialTestResponse> {
  const { baseUrl, request, signal } = opts(options);
  return request<CredentialTestResponse>({
    baseUrl,
    path: `/api/v1/workspace/ai/credentials/${encodeURIComponent(provider)}/test`,
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    signal,
  } satisfies ApiRequestOptions);
}

export async function listAiProfiles(
  options: WorkspaceAiApiOptions = {},
): Promise<PurposeProfileResponse[]> {
  const { baseUrl, request, signal } = opts(options);
  return request<PurposeProfileResponse[]>({
    baseUrl,
    path: "/api/v1/workspace/ai/profiles",
    method: "GET",
    signal,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function putAiProfile(
  purpose: string,
  body: PurposeProfileBody,
  csrfToken: string,
  options: WorkspaceAiApiOptions = {},
): Promise<PurposeProfileResponse> {
  const { baseUrl, request, signal } = opts(options);
  return request<PurposeProfileResponse>({
    baseUrl,
    path: `/api/v1/workspace/ai/profiles/${encodeURIComponent(purpose)}`,
    method: "PUT",
    headers: { "X-CSRF-Token": csrfToken },
    body,
    signal,
  } satisfies ApiRequestOptions);
}

export async function disableAiProfile(
  purpose: string,
  csrfToken: string,
  options: WorkspaceAiApiOptions = {},
): Promise<PurposeProfileResponse> {
  const { baseUrl, request, signal } = opts(options);
  return request<PurposeProfileResponse>({
    baseUrl,
    path: `/api/v1/workspace/ai/profiles/${encodeURIComponent(purpose)}/disable`,
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    signal,
  } satisfies ApiRequestOptions);
}
