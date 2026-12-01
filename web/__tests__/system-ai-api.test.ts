import { describe, expect, it, vi } from "vitest";
import { getSystemAiSettings, putSystemAiSettings } from "@/lib/api/system-ai";

const VIEW = {
  configured: true,
  primary_provider: "openrouter",
  provider_base_url: "https://openrouter.ai/api/v1",
  default_chat_model: "openai/gpt-4o-mini",
  allowed_chat_models: ["openai/gpt-4o-mini"],
  embedding_model: "openai/text-embedding-3-small",
  provider_timeout: 60,
  ollama_base_url: null,
  ollama_default_model: null,
  ollama_timeout: null,
  ollama_probe_timeout: null,
  openrouter_credential_status: "active" as const,
  openrouter_credential_key_hint: "alue",
  purpose_notes: [
    "rewrite inherits chat",
    "embedding uses the selected embedding model",
    "judge is unavailable in v1",
  ],
};

describe("system AI API client", () => {
  it("loads System AI settings without storing secrets", async () => {
    const request = vi.fn().mockResolvedValue(VIEW);
    const result = await getSystemAiSettings({
      baseUrl: "",
      request,
    });
    expect(result).toEqual(VIEW);
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai",
        method: "GET",
        headers: expect.objectContaining({ "Cache-Control": "no-store" }),
      }),
    );
  });

  it("saves with CSRF and omits blank openrouter key", async () => {
    const request = vi.fn().mockResolvedValue(VIEW);
    await putSystemAiSettings(
      "csrf-token",
      {
        primary_provider: "openrouter",
        default_chat_model: "openai/gpt-4o-mini",
        allowed_chat_models: ["openai/gpt-4o-mini"],
        embedding_model: "openai/text-embedding-3-small",
        provider_timeout: 60,
        openrouter_api_key: null,
      },
      { baseUrl: "", request },
    );
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/system/ai",
        method: "PUT",
        headers: expect.objectContaining({
          "X-CSRF-Token": "csrf-token",
          "Cache-Control": "no-store",
        }),
        body: expect.not.objectContaining({
          openrouter_api_key: expect.anything(),
        }),
      }),
    );
  });
});
