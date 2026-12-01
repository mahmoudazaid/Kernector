"use client";

import {
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api/errors";
import {
  getSystemAiDefaults,
  listEligibleProviderModels,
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
  listEligibleModels?: typeof listEligibleProviderModels;
  loadDefaults?: typeof getSystemAiDefaults;
  saveDefaults?: typeof putSystemAiDefaults;
};

type DefaultPairKey = `${SystemAiProviderId}::${string}`;

function errorMessage(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError) {
    if (caught.status === 503) {
      return "System AI settings are temporarily unavailable.";
    }
    return caught.detail || caught.title || fallback;
  }
  return fallback;
}

function pairKey(
  provider: SystemAiProviderId,
  modelId: string,
): DefaultPairKey {
  return `${provider}::${modelId}`;
}

function parsePairKey(
  value: string,
): { provider: SystemAiProviderId; modelId: string } | null {
  const separator = value.indexOf("::");
  if (separator <= 0) {
    return null;
  }
  const provider = value.slice(0, separator) as SystemAiProviderId;
  const modelId = value.slice(separator + 2);
  if (!provider || !modelId) {
    return null;
  }
  return { provider, modelId };
}

function optionLabel(card: ProviderCard, model: ProviderModel): string {
  return `${card.display_name} — ${model.model_id}`;
}

export function AiDefaultsPanel({
  apiBaseUrl,
  listProviders = listSystemAiProviders,
  listEligibleModels = listEligibleProviderModels,
  loadDefaults = getSystemAiDefaults,
  saveDefaults = putSystemAiDefaults,
}: AiDefaultsPanelProps) {
  const auth = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );
  const [providers, setProviders] = useState<ProviderCard[]>([]);
  const [chatModelsByProvider, setChatModelsByProvider] = useState<
    Partial<Record<SystemAiProviderId, ProviderModel[]>>
  >({});
  const [embeddingModelsByProvider, setEmbeddingModelsByProvider] = useState<
    Partial<Record<SystemAiProviderId, ProviderModel[]>>
  >({});
  const [defaults, setDefaults] = useState<SystemAiDefaults | null>(null);
  const [chatDefault, setChatDefault] = useState("");
  const [embeddingDefault, setEmbeddingDefault] = useState("");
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
      .then(async ([cards, nextDefaults]) => {
        setProviders(cards);
        setDefaults(nextDefaults);
        setChatDefault(
          nextDefaults.chat_provider && nextDefaults.chat_model
            ? pairKey(nextDefaults.chat_provider, nextDefaults.chat_model)
            : "",
        );
        setEmbeddingDefault(
          nextDefaults.embedding_provider && nextDefaults.embedding_model
            ? pairKey(
                nextDefaults.embedding_provider,
                nextDefaults.embedding_model,
              )
            : "",
        );
        const active = cards.filter((card) => card.status === "active");
        const entries = await Promise.all(
          active.map(async (card) => {
            const [chatModels, embeddingModels] = await Promise.all([
              listEligibleModels(card.provider, "chat", {
                baseUrl: apiBaseUrl,
                signal: controller.signal,
              }),
              listEligibleModels(card.provider, "embedding", {
                baseUrl: apiBaseUrl,
                signal: controller.signal,
              }),
            ]);
            return [card.provider, chatModels, embeddingModels] as const;
          }),
        );
        if (!controller.signal.aborted) {
          setChatModelsByProvider(
            Object.fromEntries(
              entries.map(([provider, chatModels]) => [provider, chatModels]),
            ),
          );
          setEmbeddingModelsByProvider(
            Object.fromEntries(
              entries.map(([provider, , embeddingModels]) => [
                provider,
                embeddingModels,
              ]),
            ),
          );
        }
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
  }, [apiBaseUrl, auth.user, listEligibleModels, listProviders, loadDefaults]);

  const activeProviders = useMemo(
    () => providers.filter((card) => card.status === "active"),
    [providers],
  );

  const chatOptions = useMemo(() => {
    return activeProviders.flatMap((card) => {
      const models = chatModelsByProvider[card.provider] ?? [];
      return models.map((model) => ({
        key: pairKey(card.provider, model.model_id),
        label: optionLabel(card, model),
        provider: card.provider,
        group: card.display_name,
      }));
    });
  }, [activeProviders, chatModelsByProvider]);

  const embeddingOptions = useMemo(() => {
    return activeProviders.flatMap((card) => {
      const models = embeddingModelsByProvider[card.provider] ?? [];
      return models.map((model) => ({
        key: pairKey(card.provider, model.model_id),
        label: optionLabel(card, model),
        provider: card.provider,
        group: card.display_name,
      }));
    });
  }, [activeProviders, embeddingModelsByProvider]);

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

  async function onSubmit(event: FormEvent): Promise<void> {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setStatus(null);
    try {
      const chat = parsePairKey(chatDefault);
      const embedding = parsePairKey(embeddingDefault);
      const saved = await saveDefaults(
        auth.csrfToken!,
        {
          chat_provider: chat?.provider ?? null,
          chat_model: chat?.modelId ?? null,
          embedding_provider: embedding?.provider ?? null,
          embedding_model: embedding?.modelId ?? null,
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

  function groupedOptions(
    options: Array<{ key: string; label: string; group: string }>,
  ) {
    const groups = new Map<string, Array<{ key: string; label: string }>>();
    for (const option of options) {
      const bucket = groups.get(option.group) ?? [];
      bucket.push({ key: option.key, label: option.label });
      groups.set(option.group, bucket);
    }
    return groups;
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
              <label htmlFor="ai-defaults-chat">Chat default</label>
              <select
                id="ai-defaults-chat"
                className="kern-settings-input"
                value={chatDefault}
                onChange={(event) => setChatDefault(event.target.value)}
              >
                <option value="">Select a chat model</option>
                {[...groupedOptions(chatOptions).entries()].map(
                  ([group, options]) => (
                    <optgroup key={group} label={group}>
                      {options.map((option) => (
                        <option key={option.key} value={option.key}>
                          {option.label}
                        </option>
                      ))}
                    </optgroup>
                  ),
                )}
              </select>
            </div>
          </fieldset>

          <fieldset className="kern-settings-fieldset">
            <legend>Embeddings</legend>
            <p className="kern-settings-hint">
              {defaults.embedding_reindex_note}
            </p>
            <div className="kern-settings-field">
              <label htmlFor="ai-defaults-embedding">Embedding default</label>
              <select
                id="ai-defaults-embedding"
                className="kern-settings-input"
                value={embeddingDefault}
                onChange={(event) => setEmbeddingDefault(event.target.value)}
              >
                <option value="">Select an embedding model</option>
                {[...groupedOptions(embeddingOptions).entries()].map(
                  ([group, options]) => (
                    <optgroup key={group} label={group}>
                      {options.map((option) => (
                        <option key={option.key} value={option.key}>
                          {option.label}
                        </option>
                      ))}
                    </optgroup>
                  ),
                )}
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
