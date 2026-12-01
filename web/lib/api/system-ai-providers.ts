/** Provider-first System AI Settings BFF client (#465 UX). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";

export type SystemAiProviderId = "openrouter" | "ollama";

export type ProviderCardStatus =
  | "active"
  | "disabled"
  | "revoked"
  | "connection_test_unavailable";

export type CredentialLifecycle =
  | "missing"
  | "active"
  | "disabled"
  | "revoked";

export type ModelsDiscoveryStatus = "ok" | "unavailable";
export type CatalogRefreshHealth = "ok" | "stale" | "unavailable";

export type ProviderCard = {
  provider: SystemAiProviderId;
  display_name: string;
  status: ProviderCardStatus;
  base_url: string | null;
  request_timeout: number;
  probe_timeout: number | null;
  credential_key_hint: string | null;
  credential_status: CredentialLifecycle | null;
  available_model_count: number;
  allowed_model_count: number;
  supports_embeddings: boolean;
  models_discovery_status?: ModelsDiscoveryStatus | null;
  catalog_refresh_health?: CatalogRefreshHealth | null;
  catalog_refresh_attempted_at?: string | null;
  catalog_refresh_succeeded_at?: string | null;
};

export type ProviderModelCapabilityStatus = "verified" | "unverified";
export type ModelAvailability = "available" | "unavailable";

export type ProviderModel = {
  provider: SystemAiProviderId;
  model_id: string;
  display_name: string;
  via_label: string;
  supports_chat: boolean;
  supports_embedding: boolean;
  capability_status: ProviderModelCapabilityStatus;
  enabled: boolean;
  updated_at: string;
  availability?: ModelAvailability;
  capability_source?: string | null;
  verified_at?: string | null;
};

export type SystemAiDefaults = {
  chat_provider: SystemAiProviderId | null;
  chat_model: string | null;
  embedding_provider: SystemAiProviderId | null;
  embedding_model: string | null;
  rewrite_note: string;
  judge_note: string;
  embedding_reindex_note: string;
  configuration_requires_attention?: boolean;
};

export type SystemAiProvidersApiOptions = {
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

export async function listSystemAiProviders(
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard[]> {
  const request = options.request ?? apiRequest;
  return request<ProviderCard[]>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/ai/providers",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

/** Hard-coded connection defaults — not user-configurable in Settings UX. */
export const DEFAULT_PROVIDER_REQUEST_TIMEOUT = 60;
export const DEFAULT_OLLAMA_PROBE_TIMEOUT = 5;

export async function connectAiProvider(
  csrfToken: string,
  body: {
    base_url: string;
    api_key?: string | null;
  },
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  const payload: Record<string, unknown> = {
    base_url: body.base_url.trim(),
  };
  if (body.api_key?.trim()) {
    payload.api_key = body.api_key.trim();
  }
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/ai/providers/connections",
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: payload,
  } satisfies ApiRequestOptions);
}

export async function updateAiConnection(
  csrfToken: string,
  provider: SystemAiProviderId,
  body: {
    base_url: string;
    api_key?: string | null;
  },
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  const payload: Record<string, unknown> = {
    base_url: body.base_url.trim(),
  };
  if (body.api_key?.trim()) {
    payload.api_key = body.api_key.trim();
  }
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/connection`,
    method: "PUT",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: payload,
  } satisfies ApiRequestOptions);
}

export async function rediscoverProviderModels(
  csrfToken: string,
  provider: SystemAiProviderId,
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/models/rediscover`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
  } satisfies ApiRequestOptions);
}

/** Catalog evidence refresh (#533) — OpenRouter and future catalog adapters. */
export async function refreshProviderModels(
  csrfToken: string,
  provider: SystemAiProviderId,
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/models/refresh`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
  } satisfies ApiRequestOptions);
}

export async function putOpenRouterProvider(
  csrfToken: string,
  body: {
    display_name?: string | null;
    base_url?: string | null;
    api_key?: string | null;
  },
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  const payload: Record<string, unknown> = {
    display_name: body.display_name?.trim() || null,
    base_url: body.base_url ?? null,
    request_timeout: DEFAULT_PROVIDER_REQUEST_TIMEOUT,
  };
  if (body.api_key) {
    payload.api_key = body.api_key;
  }
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/ai/providers/openrouter",
    method: "PUT",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: payload,
  } satisfies ApiRequestOptions);
}

export async function putOllamaProvider(
  csrfToken: string,
  body: {
    display_name?: string | null;
    base_url?: string | null;
  },
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/ai/providers/ollama",
    method: "PUT",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: {
      display_name: body.display_name?.trim() || null,
      base_url: body.base_url ?? null,
      request_timeout: DEFAULT_PROVIDER_REQUEST_TIMEOUT,
      probe_timeout: DEFAULT_OLLAMA_PROBE_TIMEOUT,
    },
  } satisfies ApiRequestOptions);
}

export async function rotateSystemAiProviderKey(
  csrfToken: string,
  provider: SystemAiProviderId,
  apiKey: string,
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/rotate`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: { api_key: apiKey },
  } satisfies ApiRequestOptions);
}

export async function disableSystemAiProvider(
  csrfToken: string,
  provider: SystemAiProviderId,
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/disable`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
  } satisfies ApiRequestOptions);
}

export async function enableSystemAiProvider(
  csrfToken: string,
  provider: SystemAiProviderId,
  options: SystemAiProvidersApiOptions,
): Promise<ProviderCard> {
  const request = options.request ?? apiRequest;
  return request<ProviderCard>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/enable`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
  } satisfies ApiRequestOptions);
}

export async function listProviderModels(
  provider: SystemAiProviderId,
  options: SystemAiProvidersApiOptions,
): Promise<ProviderModel[]> {
  const request = options.request ?? apiRequest;
  return request<ProviderModel[]>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/models`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function listEligibleProviderModels(
  provider: SystemAiProviderId,
  purpose: "chat" | "embedding",
  options: SystemAiProvidersApiOptions,
): Promise<ProviderModel[]> {
  const request = options.request ?? apiRequest;
  const params = new URLSearchParams({ purpose });
  return request<ProviderModel[]>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/models/eligible?${params}`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function addProviderModel(
  csrfToken: string,
  provider: SystemAiProviderId,
  body: {
    model_id: string;
    display_name?: string | null;
  },
  options: SystemAiProvidersApiOptions,
): Promise<ProviderModel> {
  const request = options.request ?? apiRequest;
  return request<ProviderModel>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/models`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: {
      model_id: body.model_id,
      display_name: body.display_name ?? null,
    },
  } satisfies ApiRequestOptions);
}

export async function setProviderModelEnabled(
  csrfToken: string,
  provider: SystemAiProviderId,
  modelId: string,
  enabled: boolean,
  options: SystemAiProvidersApiOptions,
): Promise<ProviderModel> {
  const request = options.request ?? apiRequest;
  return request<ProviderModel>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/models/enabled`,
    method: "PATCH",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: {
      model_id: modelId,
      enabled,
    },
  } satisfies ApiRequestOptions);
}

export async function removeProviderModel(
  csrfToken: string,
  provider: SystemAiProviderId,
  modelId: string,
  options: SystemAiProvidersApiOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<void>({
    baseUrl: options.baseUrl,
    path: `/api/v1/system/ai/providers/${provider}/models/remove`,
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body: { model_id: modelId },
  } satisfies ApiRequestOptions);
}

export async function getSystemAiDefaults(
  options: SystemAiProvidersApiOptions,
): Promise<SystemAiDefaults> {
  const request = options.request ?? apiRequest;
  return request<SystemAiDefaults>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/ai/defaults",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function putSystemAiDefaults(
  csrfToken: string,
  body: {
    chat_provider: SystemAiProviderId | null;
    chat_model: string | null;
    embedding_provider: SystemAiProviderId | null;
    embedding_model: string | null;
  },
  options: SystemAiProvidersApiOptions,
): Promise<SystemAiDefaults> {
  const request = options.request ?? apiRequest;
  return request<SystemAiDefaults>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/ai/defaults",
    method: "PUT",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: csrfHeaders(csrfToken),
    body,
  } satisfies ApiRequestOptions);
}
