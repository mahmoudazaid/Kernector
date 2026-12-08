"use client";

import {
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { LoadingState } from "@/components/states/LoadingState";
import { Button } from "@/components/ui/Button";
import { SoftSelect } from "@/components/ui/SoftSelect";
import { ApiError } from "@/lib/api/errors";
import {
  getSystemAiDefaults,
  listEligibleProviderModels,
  listSystemAiProviders,
  putSystemAiDefaults,
  type ProviderCard,
  type ProviderModel,
  type SystemAiDefaults,
  type SystemAiDefaultsPutBody,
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

function storedPairLabel(
  providers: ProviderCard[],
  provider: SystemAiProviderId,
  modelId: string,
  ineligible = true,
): string {
  const card = providers.find((item) => item.provider === provider);
  const name = card?.display_name ?? provider;
  if (ineligible) {
    return `${name} — ${modelId} (saved, no longer eligible)`;
  }
  return `${name} — ${modelId}`;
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
  const [judgeModelsByProvider, setJudgeModelsByProvider] = useState<
    Partial<Record<SystemAiProviderId, ProviderModel[]>>
  >({});
  const [defaults, setDefaults] = useState<SystemAiDefaults | null>(null);
  const [chatDefault, setChatDefault] = useState("");
  const [embeddingDefault, setEmbeddingDefault] = useState("");
  const [judgeDefault, setJudgeDefault] = useState("");
  const [judgeTouched, setJudgeTouched] = useState(false);
  const [judgeOptionsError, setJudgeOptionsError] = useState<string | null>(
    null,
  );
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
    setJudgeTouched(false);
    setJudgeOptionsError(null);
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
        setJudgeDefault(
          nextDefaults.judge_provider && nextDefaults.judge_model
            ? pairKey(nextDefaults.judge_provider, nextDefaults.judge_model)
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
        try {
          const judgeEntries = await Promise.all(
            active.map(async (card) => {
              const models = await listEligibleModels(card.provider, "judge", {
                baseUrl: apiBaseUrl,
                signal: controller.signal,
              });
              return [card.provider, models] as const;
            }),
          );
          if (!controller.signal.aborted) {
            setJudgeModelsByProvider(Object.fromEntries(judgeEntries));
            setJudgeOptionsError(null);
          }
        } catch (caught: unknown) {
          if (!controller.signal.aborted) {
            setJudgeModelsByProvider({});
            setJudgeOptionsError(
              errorMessage(caught, "Could not load Judge model options."),
            );
          }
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

  const judgeOptions = useMemo(() => {
    return activeProviders.flatMap((card) => {
      const models = judgeModelsByProvider[card.provider] ?? [];
      return models.map((model) => ({
        key: pairKey(card.provider, model.model_id),
        label: optionLabel(card, model),
        provider: card.provider,
        group: card.display_name,
      }));
    });
  }, [activeProviders, judgeModelsByProvider]);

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
      const payload: SystemAiDefaultsPutBody = {
        chat_provider: chat?.provider ?? null,
        chat_model: chat?.modelId ?? null,
        embedding_provider: embedding?.provider ?? null,
        embedding_model: embedding?.modelId ?? null,
      };
      if (judgeTouched) {
        const judge = parsePairKey(judgeDefault);
        payload.judge_provider = judge?.provider ?? null;
        payload.judge_model = judge?.modelId ?? null;
      }
      const saved = await saveDefaults(auth.csrfToken!, payload, {
        baseUrl: apiBaseUrl,
      });
      setDefaults(saved);
      setJudgeDefault(
        saved.judge_provider && saved.judge_model
          ? pairKey(saved.judge_provider, saved.judge_model)
          : "",
      );
      setJudgeTouched(false);
      setStatus("AI defaults saved.");
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not save AI defaults."));
    } finally {
      setSaving(false);
    }
  }

  const chatPlaceholder = "Select a chat model";
  const embeddingPlaceholder = "Select an embedding model";
  const judgePlaceholder = "No Judge default (unset)";
  const chatSelectOptions = [
    chatPlaceholder,
    ...chatOptions.map((option) => option.label),
  ];
  const embeddingSelectOptions = [
    embeddingPlaceholder,
    ...embeddingOptions.map((option) => option.label),
  ];
  const judgeEligibleMatch = judgeOptions.find(
    (option) => option.key === judgeDefault,
  );
  const judgeStoredUnknownEligibility =
    Boolean(judgeDefault) &&
    !judgeEligibleMatch &&
    Boolean(defaults?.judge_provider && defaults?.judge_model) &&
    Boolean(judgeOptionsError);
  const judgeIneligibleStored =
    Boolean(judgeDefault) &&
    !judgeEligibleMatch &&
    Boolean(defaults?.judge_provider && defaults?.judge_model) &&
    !judgeOptionsError;
  const judgeStoredDisplayLabel =
    defaults?.judge_provider && defaults?.judge_model
      ? storedPairLabel(
          providers,
          defaults.judge_provider as SystemAiProviderId,
          defaults.judge_model as string,
          judgeIneligibleStored,
        )
      : null;
  const judgeSelectOptions = [
    judgePlaceholder,
    ...judgeOptions.map((option) => option.label),
    ...(judgeIneligibleStored || judgeStoredUnknownEligibility
      ? [judgeStoredDisplayLabel as string]
      : []),
  ];
  const chatSelectValue =
    chatOptions.find((option) => option.key === chatDefault)?.label ??
    chatPlaceholder;
  const embeddingSelectValue =
    embeddingOptions.find((option) => option.key === embeddingDefault)
      ?.label ?? embeddingPlaceholder;
  const judgeSelectValue = judgeEligibleMatch
    ? judgeEligibleMatch.label
    : judgeIneligibleStored || judgeStoredUnknownEligibility
      ? (judgeStoredDisplayLabel as string)
      : judgePlaceholder;

  if (loading || !defaults) {
    return (
      <div aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading AI defaults" />
        </div>
      </div>
    );
  }

  return (
    <div className="kern-settings">
      <h1>AI Defaults</h1>
      <p className="kern-settings-lead">
        Choose which configured provider and model Kernector uses for chat,
        embeddings, and the optional default Judge. Credentials are managed
        under AI Providers.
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
      <form className="kern-settings-stack" onSubmit={onSubmit}>
        <fieldset className="kern-settings-fieldset">
          <legend>Chat</legend>
          <SoftSelect
            id="ai-defaults-chat"
            label="Chat default"
            value={chatSelectValue}
            options={chatSelectOptions}
            onChange={(label) => {
              if (label === chatPlaceholder) {
                setChatDefault("");
                return;
              }
              const match = chatOptions.find((option) => option.label === label);
              if (match) {
                setChatDefault(match.key);
              }
            }}
          />
          <p className="kern-settings-hint" role="note">
            {defaults.rewrite_note}
          </p>
        </fieldset>

        <fieldset className="kern-settings-fieldset">
          <legend>Embeddings</legend>
          <p className="kern-settings-hint">
            {defaults.embedding_reindex_note}
          </p>
          <SoftSelect
            id="ai-defaults-embedding"
            label="Embedding default"
            value={embeddingSelectValue}
            options={embeddingSelectOptions}
            onChange={(label) => {
              if (label === embeddingPlaceholder) {
                setEmbeddingDefault("");
                return;
              }
              const match = embeddingOptions.find(
                (option) => option.label === label,
              );
              if (match) {
                setEmbeddingDefault(match.key);
              }
            }}
          />
        </fieldset>

        <fieldset className="kern-settings-fieldset">
          <legend>Judge</legend>
          <p className="kern-settings-hint" role="note">
            {defaults.judge_note}
          </p>
          {judgeOptionsError ? (
            <div className="kern-settings-callout kern-settings-callout--error">
              <div role="status">{judgeOptionsError}</div>
            </div>
          ) : null}
          {judgeIneligibleStored ? (
            <p className="kern-settings-hint" role="status">
              The saved Judge is no longer eligible. Clear it or choose a new
              eligible model. Chat and Embeddings can still be saved without
              changing Judge.
            </p>
          ) : null}
          <SoftSelect
            id="ai-defaults-judge"
            label="Judge default"
            value={judgeSelectValue}
            options={judgeSelectOptions}
            onChange={(label) => {
              if (label === judgePlaceholder) {
                setJudgeTouched(true);
                setJudgeDefault("");
                return;
              }
              const match = judgeOptions.find(
                (option) => option.label === label,
              );
              if (match) {
                setJudgeTouched(true);
                setJudgeDefault(match.key);
                return;
              }
              // Saved label is display-only when options failed or pair is
              // ineligible: preserve the prior pair without marking touched.
              if (
                judgeStoredDisplayLabel &&
                (judgeIneligibleStored || judgeStoredUnknownEligibility) &&
                defaults.judge_provider &&
                defaults.judge_model &&
                label === judgeStoredDisplayLabel
              ) {
                setJudgeTouched(false);
                setJudgeDefault(
                  pairKey(defaults.judge_provider, defaults.judge_model),
                );
              }
            }}
          />
        </fieldset>

        <Button type="submit" disabled={saving}>
          {saving ? "Saving…" : "Save"}
        </Button>
      </form>
    </div>
  );
}
