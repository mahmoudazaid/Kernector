/** System AI Settings BFF client (#465). */

import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";

export type OpenRouterCredentialStatus =
  | "missing"
  | "active"
  | "disabled"
  | "revoked";

export type SystemAiSettingsResponse = {
  configured: boolean;
  primary_provider: string | null;
  provider_base_url: string | null;
  default_chat_model: string | null;
  allowed_chat_models: string[];
  embedding_model: string | null;
  provider_timeout: number | null;
  ollama_base_url: string | null;
  ollama_default_model: string | null;
  ollama_timeout: number | null;
  ollama_probe_timeout: number | null;
  openrouter_credential_status: OpenRouterCredentialStatus;
  openrouter_credential_key_hint: string | null;
  purpose_notes: string[];
};

export type SystemAiSettingsUpdate = {
  primary_provider: "openrouter" | "ollama";
  provider_base_url?: string | null;
  default_chat_model: string;
  allowed_chat_models: string[];
  embedding_model: string;
  provider_timeout: number;
  ollama_base_url?: string | null;
  ollama_default_model?: string | null;
  ollama_timeout?: number | null;
  ollama_probe_timeout?: number | null;
  openrouter_api_key?: string | null;
};

export type SystemAiApiOptions = {
  baseUrl: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

export async function getSystemAiSettings(
  options: SystemAiApiOptions,
): Promise<SystemAiSettingsResponse> {
  const request = options.request ?? apiRequest;
  return request<SystemAiSettingsResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/ai",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: { "Cache-Control": "no-store" },
  } satisfies ApiRequestOptions);
}

export async function putSystemAiSettings(
  csrfToken: string,
  body: SystemAiSettingsUpdate,
  options: SystemAiApiOptions,
): Promise<SystemAiSettingsResponse> {
  const request = options.request ?? apiRequest;
  const payload: Record<string, unknown> = {
    primary_provider: body.primary_provider,
    provider_base_url: body.provider_base_url ?? null,
    default_chat_model: body.default_chat_model,
    allowed_chat_models: body.allowed_chat_models,
    embedding_model: body.embedding_model,
    provider_timeout: body.provider_timeout,
    ollama_base_url: body.ollama_base_url ?? null,
    ollama_default_model: body.ollama_default_model ?? null,
    ollama_timeout: body.ollama_timeout ?? null,
    ollama_probe_timeout: body.ollama_probe_timeout ?? null,
  };
  if (body.openrouter_api_key) {
    payload.openrouter_api_key = body.openrouter_api_key;
  }
  return request<SystemAiSettingsResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/system/ai",
    method: "PUT",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    headers: {
      "Cache-Control": "no-store",
      "X-CSRF-Token": csrfToken,
    },
    body: payload,
  } satisfies ApiRequestOptions);
}
