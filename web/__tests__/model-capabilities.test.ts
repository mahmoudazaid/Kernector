import { describe, expect, it } from "vitest";
import {
  deriveModelCapabilities,
  friendlyModelName,
  viaLabelFor,
} from "@/lib/system-ai/model-capabilities";

describe("deriveModelCapabilities", () => {
  it("does not infer direct-provider identity from OpenRouter prefixes", () => {
    expect(
      deriveModelCapabilities("openrouter", "anthropic/claude-sonnet-4.5"),
    ).toEqual({ supports_chat: true, supports_embedding: false });
    expect(
      deriveModelCapabilities("openrouter", "google/gemini-2.5-flash"),
    ).toEqual({ supports_chat: true, supports_embedding: false });
    expect(
      deriveModelCapabilities("openrouter", "openai/gpt-4o-mini"),
    ).toEqual({ supports_chat: true, supports_embedding: false });
    expect(viaLabelFor("openrouter")).toBe("via OpenRouter");
  });

  it("only marks verified embedding model IDs as embedding-capable", () => {
    expect(
      deriveModelCapabilities(
        "openrouter",
        "openai/text-embedding-3-small",
      ),
    ).toEqual({ supports_chat: false, supports_embedding: true });
    expect(
      deriveModelCapabilities("openrouter", "openai/text-embedding-3-large"),
    ).toEqual({ supports_chat: false, supports_embedding: true });
  });

  it("treats Ollama models as chat-only in v1", () => {
    expect(deriveModelCapabilities("ollama", "nomic-embed-text")).toEqual({
      supports_chat: true,
      supports_embedding: false,
    });
    expect(viaLabelFor("ollama")).toBe("via Ollama");
  });

  it("builds friendly names from the model leaf", () => {
    expect(friendlyModelName("anthropic/claude-sonnet-4.5")).toBe(
      "claude sonnet 4.5",
    );
  });
});
