"use client";

import {
  useEffect,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api/errors";
import {
  getSystemAiDefaults,
  listProviderModels,
  listSystemAiProviders,
  putSystemAiDefaults,
  type ProviderCard,
  type ProviderModel,
  type SystemAiDefaults,
  type SystemAiProviderId,
  type SystemAiProvidersApiOptions,
} from "@/lib/api/system-ai-providers";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";
import { canManageSystemSettings } from "@/lib/auth/types";

export type AiDefaultsPanelProps = {
  apiBaseUrl: string;
  listProviders?: (
    options: SystemAiProvidersApiOptions,
  ) => Promise<ProviderCard[]>;
  listModels?: typeof listProviderModels;
  loadDefaults?: typeof getSystemAiDefaults;
  saveDefaults?: typeof putSystemAiDefaults;
};

function errorMessage(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError) {
    if (caught.status === 503) {
      return "System AI settings are temporarily unavailable.";
    }
    return caught.detail || caught.title || fallback;
  }
  return fallback;
}

function modelLabel(model: ProviderModel): string {
  return `${model.display_name} — ${model.via_label}`;
}

export function AiDefaultsPanel({
  apiBaseUrl,
  listProviders = listSystemAiProviders,
  listModels = listProviderModels,
  loadDefaults = getSystemAiDefaults,
  saveDefaults = putSystemAiDefaults,
}: AiDefaultsPanelProps) {
  const auth = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );
  const [providers, setProviders] = useState<ProviderCard[]>([]);
  const [chatModels, setChatModels] = useState<ProviderModel[]>([]);
  const [embeddingModels, setEmbeddingModels] = useState<ProviderModel[]>([]);
  const [defaults, setDefaults] = useState<SystemAiDefaults | null>(null);
  const [chatProvider, setChatProvider] = useState<SystemAiProviderId | "">("");
  const [chatModel, setChatModel] = useState("");
  const [embeddingProvider, setEmbeddingProvider] = useState<
    SystemAiProviderId | ""
  >("");
  const [embeddingModel, setEmbeddingModel] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  useEffect(() => {
    if (!canManageSystemSettings(auth.user)) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    void Promise.all([
      listProviders({ baseUrl: apiBaseUrl, signal: controller.signal }),
      loadDefaults({ baseUrl: apiBaseUrl, signal: controller.signal }),
    ])
      .then(([cards, nextDefaults]) => {
        setProviders(cards);
        setDefaults(nextDefaults);
        setChatProvider(nextDefaults.chat_provider ?? "");
        setChatModel(nextDefaults.chat_model ?? "");
        setEmbeddingProvider(nextDefaults.embedding_provider ?? "");
        setEmbeddingModel(nextDefaults.embedding_model ?? "");
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(errorMessage(caught, "Could not load AI defaults."));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [apiBaseUrl, auth.user, listProviders, loadDefaults]);

  useEffect(() => {
    if (!chatProvider) {
      setChatModels([]);
      return;
    }
    const controller = new AbortController();
    void listModels(chatProvider, {
      baseUrl: apiBaseUrl,
      signal: controller.signal,
    })
      .then((models) => {
        setChatModels(
          models.filter((model) => model.supports_chat && model.enabled),
        );
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(errorMessage(caught, "Could not load chat models."));
        }
      });
    return () => controller.abort();
  }, [apiBaseUrl, chatProvider, listModels]);

  useEffect(() => {
    if (!embeddingProvider) {
      setEmbeddingModels([]);
      return;
    }
    const controller = new AbortController();
    void listModels(embeddingProvider, {
      baseUrl: apiBaseUrl,
      signal: controller.signal,
    })
      .then((models) => {
        setEmbeddingModels(
          models.filter(
            (model) => model.supports_embedding && model.enabled,
          ),
        );
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(errorMessage(caught, "Could not load embedding models."));
        }
      });
    return () => controller.abort();
  }, [apiBaseUrl, embeddingProvider, listModels]);

  if (!canManageSystemSettings(auth.user) || !auth.csrfToken) {
    return (
      <div className="kern-settings">
        <h1>AI Defaults</h1>
        <p className="kern-settings-lead" role="status">
          System administrator access is required to manage AI defaults.
        </p>
      </div>
    );
  }

  const activeProviders = providers.filter(
    (card) => card.status === "active",
  );
  const embeddingProviders = activeProviders.filter(
    (card) => card.supports_embeddings,
  );

  async function onSubmit(event: FormEvent): Promise<void> {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setStatus(null);
    try {
      const saved = await saveDefaults(
        auth.csrfToken!,
        {
          chat_provider: chatProvider || null,
          chat_model: chatModel || null,
          embedding_provider: embeddingProvider || null,
          embedding_model: embeddingModel || null,
        },
        { baseUrl: apiBaseUrl },
      );
      setDefaults(saved);
      setStatus("AI defaults saved.");
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not save AI defaults."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="kern-settings">
      <h1>AI Defaults</h1>
      <p className="kern-settings-lead">
        Choose which configured provider and model Kernector uses for chat and
        embeddings. Credentials are managed under AI Providers.
      </p>
      {error ? (
        <div className="kern-settings-callout kern-settings-callout--error">
          <div role="alert">{error}</div>
        </div>
      ) : null}
      {status ? (
        <p className="kern-settings-hint" role="status">
          {status}
        </p>
      ) : null}
      {loading || !defaults ? (
        <p role="status">Loading AI defaults…</p>
      ) : (
        <form className="kern-settings-stack" onSubmit={onSubmit}>
          <fieldset className="kern-settings-fieldset">
            <legend>Chat</legend>
            <div className="kern-settings-field">
              <label htmlFor="ai-defaults-chat-provider">Chat provider</label>
              <select
                id="ai-defaults-chat-provider"
                className="kern-settings-input"
                value={chatProvider}
                onChange={(event) => {
                  setChatProvider(
                    event.target.value as SystemAiProviderId | "",
                  );
                  setChatModel("");
                }}
              >
                <option value="">Select a provider</option>
                {activeProviders.map((card) => (
                  <option key={card.provider} value={card.provider}>
                    {card.display_name}
                  </option>
                ))}
              </select>
            </div>
            <div className="kern-settings-field">
              <label htmlFor="ai-defaults-chat-model">Chat model</label>
              <select
                id="ai-defaults-chat-model"
                className="kern-settings-input"
                value={chatModel}
                onChange={(event) => setChatModel(event.target.value)}
              >
                <option value="">Select a model</option>
                {chatModels.map((model) => (
                  <option key={model.model_id} value={model.model_id}>
                    {modelLabel(model)}
                  </option>
                ))}
              </select>
            </div>
          </fieldset>

          <fieldset className="kern-settings-fieldset">
            <legend>Embeddings</legend>
            <p className="kern-settings-hint">
              {defaults.embedding_reindex_note}
            </p>
            <div className="kern-settings-field">
              <label htmlFor="ai-defaults-embedding-provider">
                Embedding provider
              </label>
              <select
                id="ai-defaults-embedding-provider"
                className="kern-settings-input"
                value={embeddingProvider}
                onChange={(event) => {
                  setEmbeddingProvider(
                    event.target.value as SystemAiProviderId | "",
                  );
                  setEmbeddingModel("");
                }}
              >
                <option value="">Select a provider</option>
                {embeddingProviders.map((card) => (
                  <option key={card.provider} value={card.provider}>
                    {card.display_name}
                  </option>
                ))}
              </select>
            </div>
            <div className="kern-settings-field">
              <label htmlFor="ai-defaults-embedding-model">
                Embedding model
              </label>
              <select
                id="ai-defaults-embedding-model"
                className="kern-settings-input"
                value={embeddingModel}
                onChange={(event) => setEmbeddingModel(event.target.value)}
              >
                <option value="">Select a model</option>
                {embeddingModels.map((model) => (
                  <option key={model.model_id} value={model.model_id}>
                    {modelLabel(model)}
                  </option>
                ))}
              </select>
            </div>
          </fieldset>

          <fieldset className="kern-settings-fieldset">
            <legend>Rewrite</legend>
            <p className="kern-settings-hint" role="note">
              {defaults.rewrite_note}
            </p>
          </fieldset>

          <fieldset className="kern-settings-fieldset">
            <legend>Judge</legend>
            <p className="kern-settings-hint" role="note">
              {defaults.judge_note}
            </p>
          </fieldset>

          <Button type="submit" disabled={saving}>
            {saving ? "Saving…" : "Save AI defaults"}
          </Button>
        </form>
      )}
    </div>
  );
}
