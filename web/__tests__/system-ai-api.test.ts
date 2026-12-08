import { describe, expect, it, vi } from "vitest";
import {
  DEFAULT_OLLAMA_PROBE_TIMEOUT,
  DEFAULT_PROVIDER_REQUEST_TIMEOUT,
  connectAiProvider,
  listSystemAiProviders,
  putOllamaProvider,
  putOpenRouterProvider,
  putSystemAiDefaults,
  refreshProviderModels,
  setProviderModelEnabled,
  updateAiConnection,
} from "@/lib/api/system-ai-providers";

const CARD = {
  provider: "openrouter" as const,
  display_name: "OpenRouter",
  status: "active" as const,
  base_url: "https://openrouter.ai/api/v1",
  request_timeout: 60,
  probe_timeout: null,
  credential_key_hint: "alue",
  credential_status: "active" as const,
  available_model_count: 0,
  allowed_model_count: 0,
  supports_embeddings: true,
};

describe("system AI providers API client", () => {
  it("lists providers without secrets", async () => {
    const request = vi.fn().mockResolvedValue([CARD]);
    const result = await listSystemAiProviders({ baseUrl: "", request });
    expect(result).toEqual([CARD]);
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai/providers",
        method: "GET",
        headers: expect.objectContaining({ "Cache-Control": "no-store" }),
      }),
    );
  });

  it("connects with URL and optional write-only key only", async () => {
    const request = vi.fn().mockResolvedValue(CARD);
    await connectAiProvider(
      "csrf-token",
      { base_url: "https://openrouter.ai/api/v1", api_key: "sk-secret" },
      { baseUrl: "", request },
    );
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai/providers/connections",
        method: "POST",
        body: {
          base_url: "https://openrouter.ai/api/v1",
          api_key: "sk-secret",
        },
      }),
    );
    await updateAiConnection(
      "csrf-token",
      "openrouter",
      { base_url: "https://openrouter.ai/api/v1" },
      { baseUrl: "", request },
    );
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai/providers/openrouter/connection",
        method: "PUT",
        body: { base_url: "https://openrouter.ai/api/v1" },
      }),
    );
    await refreshProviderModels("csrf-token", "ollama", {
      baseUrl: "",
      request,
    });
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai/providers/ollama/models/refresh",
        method: "POST",
      }),
    );
    await refreshProviderModels("csrf-token", "openrouter", {
      baseUrl: "",
      request,
    });
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai/providers/openrouter/models/refresh",
        method: "POST",
        headers: expect.objectContaining({
          "X-CSRF-Token": "csrf-token",
          "Cache-Control": "no-store",
        }),
      }),
    );
    await setProviderModelEnabled(
      "csrf-token",
      "openrouter",
      "openai/text-embedding-3-small",
      true,
      { baseUrl: "", request },
    );
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai/providers/openrouter/models/enabled",
        method: "PATCH",
        headers: expect.objectContaining({
          "X-CSRF-Token": "csrf-token",
          "Cache-Control": "no-store",
        }),
        body: {
          model_id: "openai/text-embedding-3-small",
          enabled: true,
        },
      }),
    );
  });

  it("saves OpenRouter with CSRF, hard-coded timeout, and omits blank api key", async () => {
    const request = vi.fn().mockResolvedValue(CARD);
    await putOpenRouterProvider(
      "csrf-token",
      { api_key: null },
      { baseUrl: "", request },
    );
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai/providers/openrouter",
        method: "PUT",
        headers: expect.objectContaining({
          "X-CSRF-Token": "csrf-token",
          "Cache-Control": "no-store",
        }),
        body: expect.objectContaining({
          request_timeout: DEFAULT_PROVIDER_REQUEST_TIMEOUT,
        }),
      }),
    );
    const body = request.mock.calls[0][0].body as Record<string, unknown>;
    expect(body).not.toHaveProperty("api_key");
    expect(body.request_timeout).toBe(60);
  });

  it("saves Ollama without an api_key field and with hard-coded timeouts", async () => {
    const request = vi.fn().mockResolvedValue({
      ...CARD,
      provider: "ollama",
      display_name: "Ollama",
      supports_embeddings: false,
    });
    await putOllamaProvider(
      "csrf-token",
      {
        base_url: "http://localhost:11434",
      },
      { baseUrl: "", request },
    );
    const body = request.mock.calls[0][0].body as Record<string, unknown>;
    expect(body).not.toHaveProperty("api_key");
    expect(body.request_timeout).toBe(DEFAULT_PROVIDER_REQUEST_TIMEOUT);
    expect(body.probe_timeout).toBe(DEFAULT_OLLAMA_PROBE_TIMEOUT);
    expect(body.request_timeout).toBe(60);
    expect(body.probe_timeout).toBe(5);
  });

  it("saves defaults with CSRF", async () => {
    const request = vi.fn().mockResolvedValue({
      chat_provider: "openrouter",
      chat_model: "openai/gpt-4o-mini",
      embedding_provider: null,
      embedding_model: null,
      rewrite_note: "Uses the Chat provider and model in v1",
      judge_provider: null,
      judge_model: null,
      judge_note:
        "Optional deployment default Judge. Workflows that request the judge purpose use this Settings selection; rubric and scoring stay with each workflow owner.",
      embedding_reindex_note: "Changing the embedding model can require reindexing all Workspaces.",
    });
    await putSystemAiDefaults(
      "csrf-token",
      {
        chat_provider: "openrouter",
        chat_model: "openai/gpt-4o-mini",
        embedding_provider: null,
        embedding_model: null,
        judge_provider: null,
        judge_model: null,
      },
      { baseUrl: "", request },
    );
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai/defaults",
        method: "PUT",
        headers: expect.objectContaining({ "X-CSRF-Token": "csrf-token" }),
      }),
    );
  });
});
