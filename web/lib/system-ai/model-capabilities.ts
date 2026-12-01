/** Client-side model capability helpers for System AI Settings (#465). */

export type SystemAiProviderId = "openrouter" | "ollama";

export type DerivedModelCapabilities = {
  supports_chat: boolean;
  supports_embedding: boolean;
};

const OPENROUTER_EMBEDDING_MODELS = new Set([
  "openai/text-embedding-3-small",
  "openai/text-embedding-3-large",
  "openai/text-embedding-ada-002",
  "qwen/qwen3-embedding-8b",
  "qwen/qwen3-embedding-4b",
  "google/gemini-embedding-001",
  "google/text-embedding-004",
  "thenlper/gte-large",
  "thenlper/gte-base",
  "intfloat/e5-large-v2",
  "intfloat/e5-base-v2",
  "nomic-ai/nomic-embed-text-v1.5",
  "nomic-ai/nomic-embed-text-v1",
]);

const OPENROUTER_CHAT_NAMESPACES = new Set([
  "openai",
  "anthropic",
  "google",
  "meta-llama",
  "mistralai",
  "qwen",
  "deepseek",
  "cohere",
  "perplexity",
  "x-ai",
]);

const PROVIDER_LABELS: Record<string, string> = {
  openrouter: "OpenRouter",
  ollama: "Ollama",
};

export function deriveModelCapabilities(
  provider: string,
  modelId: string,
): DerivedModelCapabilities {
  const mid = modelId.trim();
  const known = provider.trim();

  if (known === "openrouter") {
    if (OPENROUTER_EMBEDDING_MODELS.has(mid)) {
      return { supports_chat: false, supports_embedding: true };
    }
    const namespace = mid.split("/", 1)[0] ?? "";
    if (OPENROUTER_CHAT_NAMESPACES.has(namespace)) {
      return { supports_chat: true, supports_embedding: false };
    }
    return { supports_chat: false, supports_embedding: false };
  }

  if (known === "ollama") {
    // v1: Ollama allowlist is chat-routing only.
    return { supports_chat: true, supports_embedding: false };
  }

  return { supports_chat: false, supports_embedding: false };
}

export function friendlyModelName(modelId: string): string {
  const leaf = modelId.trim().split("/").pop() ?? modelId;
  return leaf.replace(/-/g, " ").replace(/_/g, " ").trim() || modelId;
}

export function viaLabelFor(provider: string): string {
  return `via ${PROVIDER_LABELS[provider] ?? provider}`;
}
