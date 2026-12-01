"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
  type RefObject,
} from "react";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { DialogFrame } from "@/components/ui/DialogFrame";
import { ApiError } from "@/lib/api/errors";
import {
  addProviderModel,
  disableSystemAiProvider,
  enableSystemAiProvider,
  listProviderModels,
  listSystemAiProviders,
  putOllamaProvider,
  putOpenRouterProvider,
  removeProviderModel,
  type ProviderCard,
  type ProviderModel,
  type SystemAiProviderId,
  type SystemAiProvidersApiOptions,
} from "@/lib/api/system-ai-providers";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";
import { canManageSystemSettings } from "@/lib/auth/types";

export type AiProvidersPanelProps = {
  apiBaseUrl: string;
  listProviders?: (
    options: SystemAiProvidersApiOptions,
  ) => Promise<ProviderCard[]>;
  saveOpenRouter?: typeof putOpenRouterProvider;
  saveOllama?: typeof putOllamaProvider;
  disableProvider?: typeof disableSystemAiProvider;
  enableProvider?: typeof enableSystemAiProvider;
  listModels?: typeof listProviderModels;
  addModel?: typeof addProviderModel;
  removeModel?: typeof removeProviderModel;
};

type AddStep = "choose" | "openrouter" | "ollama";

const STATUS_LABEL: Record<ProviderCard["status"], string> = {
  configured: "Active",
  disabled: "Disabled",
  revoked: "Revoked",
  connection_test_unavailable: "Unavailable",
};

function statusClassName(status: ProviderCard["status"]): string {
  if (status === "configured") {
    return "kern-source-status";
  }
  if (status === "connection_test_unavailable") {
    return "kern-source-status is-setup";
  }
  return "kern-source-status is-muted";
}

const PROVIDER_LOGOS: Record<
  SystemAiProviderId,
  { src: string; width: number; height: number }
> = {
  ollama: {
    src: "/brand/providers/ollama.png",
    width: 460,
    height: 460,
  },
  openrouter: {
    src: "/brand/providers/openrouter.svg",
    width: 1024,
    height: 730,
  },
};

function ProviderLogo({ provider }: { provider: SystemAiProviderId }) {
  const logo = PROVIDER_LOGOS[provider];
  return (
    // eslint-disable-next-line @next/next/no-img-element -- static brand asset from /public
    <img
      className="kern-provider-logo-img"
      src={logo.src}
      alt=""
      width={logo.width}
      height={logo.height}
      decoding="async"
    />
  );
}

function errorMessage(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError) {
    if (caught.status === 503) {
      return "System AI settings are temporarily unavailable.";
    }
    return caught.detail || caught.title || fallback;
  }
  return fallback;
}

export function AiProvidersPanel({
  apiBaseUrl,
  listProviders = listSystemAiProviders,
  saveOpenRouter = putOpenRouterProvider,
  saveOllama = putOllamaProvider,
  disableProvider = disableSystemAiProvider,
  enableProvider = enableSystemAiProvider,
  listModels = listProviderModels,
  addModel = addProviderModel,
  removeModel = removeProviderModel,
}: AiProvidersPanelProps) {
  const auth = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );
  const [providers, setProviders] = useState<ProviderCard[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [addStep, setAddStep] = useState<AddStep>("choose");
  const [editingProvider, setEditingProvider] = useState<ProviderCard | null>(
    null,
  );
  const [manageProvider, setManageProvider] = useState<ProviderCard | null>(
    null,
  );
  const [disableTarget, setDisableTarget] = useState<ProviderCard | null>(null);
  const addTriggerRef = useRef<HTMLButtonElement>(null);
  const manageTriggerRef = useRef<HTMLButtonElement | null>(null);

  function openAddProvider(): void {
    setEditingProvider(null);
    setAddStep("choose");
    setAddOpen(true);
  }

  function openEditConnection(card: ProviderCard): void {
    setEditingProvider(card);
    setAddStep(card.provider);
    setAddOpen(true);
  }

  async function reload(signal?: AbortSignal): Promise<void> {
    const cards = await listProviders({ baseUrl: apiBaseUrl, signal });
    setProviders(cards);
  }

  useEffect(() => {
    if (!canManageSystemSettings(auth.user)) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    void reload(controller.signal)
      .catch((caught: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(errorMessage(caught, "Could not load AI providers."));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [apiBaseUrl, auth.user, listProviders]);

  if (!canManageSystemSettings(auth.user) || !auth.csrfToken) {
    return (
      <div className="kern-settings">
        <h1>AI Providers</h1>
        <p className="kern-settings-lead" role="status">
          System administrator access is required to manage AI providers.
        </p>
      </div>
    );
  }

  const csrf = auth.csrfToken;
  const configuredIds = new Set(providers.map((item) => item.provider));

  return (
    <div className="kern-settings kern-settings--wide">
      <h1>AI Providers</h1>
      <p className="kern-settings-lead">
        Connect the AI services available to this Kernector deployment.
      </p>
      {error ? (
        <div className="kern-settings-callout kern-settings-callout--error">
          <div role="alert">{error}</div>
        </div>
      ) : null}

      {loading ? (
        <p role="status">Loading AI providers…</p>
      ) : providers.length === 0 ? (
        <div className="kern-settings-empty" role="status">
          <p>No AI providers configured</p>
          <Button ref={addTriggerRef} onClick={openAddProvider}>
            Add
          </Button>
        </div>
      ) : (
        <div className="kern-provider-list">
          <div className="kern-provider-toolbar">
            <Button ref={addTriggerRef} onClick={openAddProvider}>
              Add
            </Button>
          </div>
          <div className="kern-provider-grid">
            {providers.map((card) => (
              <article
                key={card.provider}
                className="kern-provider-card"
                aria-label={`${card.display_name} provider`}
              >
                <header className="kern-provider-card-header">
                  <h2>{card.display_name}</h2>
                  <span
                    className={statusClassName(card.status)}
                    role="status"
                  >
                    {STATUS_LABEL[card.status]}
                  </span>
                </header>
                <div className="kern-provider-logo" aria-hidden="true">
                  <span className="kern-provider-logo-mark">
                    <ProviderLogo provider={card.provider} />
                  </span>
                </div>
                <dl className="kern-provider-meta">
                  <dt>Active models</dt>
                  <dd>{card.allowed_model_count}</dd>
                </dl>
                <div className="kern-provider-actions">
                  <Button
                    variant="secondary"
                    onClick={(event) => {
                      manageTriggerRef.current = event.currentTarget;
                      setManageProvider(card);
                    }}
                  >
                    Manage models
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() => openEditConnection(card)}
                  >
                    Edit connection
                  </Button>
                  {card.status === "disabled" ? (
                    <Button
                      variant="secondary"
                      onClick={() => {
                        void enableProvider(csrf, card.provider, {
                          baseUrl: apiBaseUrl,
                        })
                          .then(async () => {
                            setError(null);
                            await reload();
                          })
                          .catch((caught: unknown) => {
                            setError(
                              errorMessage(
                                caught,
                                "Could not enable provider.",
                              ),
                            );
                          });
                      }}
                    >
                      Enable
                    </Button>
                  ) : (
                    <Button
                      variant="secondary"
                      onClick={() => setDisableTarget(card)}
                    >
                      Disable
                    </Button>
                  )}
                </div>
              </article>
            ))}
          </div>
        </div>
      )}

      <AddProviderDialog
        open={addOpen}
        step={addStep}
        setStep={setAddStep}
        configuredIds={configuredIds}
        editingProvider={editingProvider}
        restoreFocusRef={addTriggerRef}
        onDismiss={() => {
          setAddOpen(false);
          setAddStep("choose");
          setEditingProvider(null);
        }}
        onSaved={async () => {
          setAddOpen(false);
          setAddStep("choose");
          setEditingProvider(null);
          setError(null);
          await reload();
        }}
        onError={setError}
        csrfToken={csrf}
        apiBaseUrl={apiBaseUrl}
        saveOpenRouter={saveOpenRouter}
        saveOllama={saveOllama}
      />

      {manageProvider ? (
        <ManageModelsDialog
          provider={manageProvider}
          csrfToken={csrf}
          apiBaseUrl={apiBaseUrl}
          restoreFocusRef={manageTriggerRef}
          listModels={listModels}
          addModel={addModel}
          removeModel={removeModel}
          onDismiss={() => setManageProvider(null)}
          onChanged={async () => {
            setError(null);
            await reload();
          }}
          onError={setError}
        />
      ) : null}

      <ConfirmDialog
        open={disableTarget !== null}
        title="Disable provider?"
        description={
          disableTarget
            ? `Disable ${disableTarget.display_name}? It cannot be selected in AI Defaults while disabled. If it is currently used by defaults, change defaults first.`
            : ""
        }
        confirmLabel="Disable"
        tone="danger"
        onCancel={() => setDisableTarget(null)}
        onConfirm={() => {
          if (!disableTarget) {
            return;
          }
          const target = disableTarget;
          setDisableTarget(null);
          void disableProvider(csrf, target.provider, { baseUrl: apiBaseUrl })
            .then(async () => {
              setError(null);
              await reload();
            })
            .catch((caught: unknown) => {
              setError(errorMessage(caught, "Could not disable provider."));
            });
        }}
      />
    </div>
  );
}

function AddProviderDialog({
  open,
  step,
  setStep,
  configuredIds,
  editingProvider,
  restoreFocusRef,
  onDismiss,
  onSaved,
  onError,
  csrfToken,
  apiBaseUrl,
  saveOpenRouter,
  saveOllama,
}: {
  open: boolean;
  step: AddStep;
  setStep: (step: AddStep) => void;
  configuredIds: Set<SystemAiProviderId>;
  editingProvider: ProviderCard | null;
  restoreFocusRef: RefObject<HTMLElement | null>;
  onDismiss: () => void;
  onSaved: () => Promise<void>;
  onError: (message: string) => void;
  csrfToken: string;
  apiBaseUrl: string;
  saveOpenRouter: typeof putOpenRouterProvider;
  saveOllama: typeof putOllamaProvider;
}) {
  const titleId = useId();
  const descriptionId = useId();
  const initialRef = useRef<HTMLButtonElement>(null);
  const [openrouterKey, setOpenrouterKey] = useState("");
  const [openrouterBaseUrl, setOpenrouterBaseUrl] = useState(
    "https://openrouter.ai/api/v1",
  );
  const [ollamaBaseUrl, setOllamaBaseUrl] = useState("http://localhost:11434");
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const updatingOpenRouter =
    editingProvider?.provider === "openrouter" ||
    (step === "openrouter" && configuredIds.has("openrouter"));
  const dialogTitle =
    step === "choose"
      ? "Add provider"
      : editingProvider
        ? `Edit ${editingProvider.display_name} connection`
        : step === "openrouter"
          ? "Connect OpenRouter"
          : "Connect Ollama";

  useEffect(() => {
    if (!open) {
      setOpenrouterKey("");
      setLocalError(null);
      setBusy(false);
      return;
    }
    if (editingProvider?.provider === "openrouter") {
      setOpenrouterBaseUrl(
        editingProvider.base_url ?? "https://openrouter.ai/api/v1",
      );
      setOpenrouterKey("");
      return;
    }
    if (editingProvider?.provider === "ollama") {
      setOllamaBaseUrl(editingProvider.base_url ?? "http://localhost:11434");
      return;
    }
    setOpenrouterBaseUrl("https://openrouter.ai/api/v1");
    setOllamaBaseUrl("http://localhost:11434");
  }, [open, editingProvider]);

  useEffect(() => {
    return () => {
      setOpenrouterKey("");
    };
  }, []);

  async function submitOpenRouter(event: FormEvent): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setLocalError(null);
    try {
      await saveOpenRouter(
        csrfToken,
        {
          base_url: openrouterBaseUrl.trim() || null,
          api_key: openrouterKey.trim() || null,
        },
        { baseUrl: apiBaseUrl },
      );
      setOpenrouterKey("");
      await onSaved();
    } catch (caught: unknown) {
      const message = errorMessage(caught, "Could not save OpenRouter.");
      setLocalError(message);
      onError(message);
    } finally {
      setBusy(false);
    }
  }

  async function submitOllama(event: FormEvent): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setLocalError(null);
    try {
      await saveOllama(
        csrfToken,
        {
          base_url: ollamaBaseUrl.trim() || null,
        },
        { baseUrl: apiBaseUrl },
      );
      await onSaved();
    } catch (caught: unknown) {
      const message = errorMessage(caught, "Could not save Ollama.");
      setLocalError(message);
      onError(message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <DialogFrame
      open={open}
      titleId={titleId}
      descriptionId={descriptionId}
      initialFocusRef={initialRef}
      restoreFocusRef={restoreFocusRef}
      onDismiss={onDismiss}
      panelClassName="kern-dialog-panel--settings"
    >
      <h2 id={titleId} className="kern-dialog-title">
        {dialogTitle}
      </h2>
      <p id={descriptionId} className="kern-dialog-body">
        {step === "choose"
          ? "Choose an AI service to connect. Models are configured after the provider exists."
          : "Connection details only. Defaults and models are configured separately."}
      </p>
      {localError ? (
        <div className="kern-settings-callout kern-settings-callout--error">
          <div role="alert">{localError}</div>
        </div>
      ) : null}

      {step === "choose" ? (
        <div className="kern-settings-stack">
          <Button
            ref={initialRef}
            variant="secondary"
            onClick={() => setStep("openrouter")}
          >
            OpenRouter
            {configuredIds.has("openrouter") ? " (update connection)" : ""}
          </Button>
          <Button
            variant="secondary"
            onClick={() => setStep("ollama")}
          >
            Ollama
            {configuredIds.has("ollama") ? " (update connection)" : ""}
          </Button>
          <Button variant="secondary" disabled>
            OpenAI — Coming later
          </Button>
          <Button variant="secondary" disabled>
            Anthropic — Coming later
          </Button>
          <Button variant="secondary" disabled>
            Gemini — Coming later
          </Button>
          <div className="kern-dialog-actions">
            <Button variant="secondary" onClick={onDismiss}>
              Cancel
            </Button>
          </div>
        </div>
      ) : null}

      {step === "openrouter" ? (
        <form className="kern-settings-stack" onSubmit={submitOpenRouter}>
          <div className="kern-settings-field">
            <label htmlFor="add-or-display-name">Display name</label>
            <input
              id="add-or-display-name"
              className="kern-settings-input"
              value="OpenRouter"
              readOnly
            />
          </div>
          <div className="kern-settings-field">
            <label htmlFor="add-or-base-url">Base URL</label>
            <input
              id="add-or-base-url"
              className="kern-settings-input"
              type="url"
              value={openrouterBaseUrl}
              onChange={(event) => setOpenrouterBaseUrl(event.target.value)}
            />
          </div>
          <div className="kern-settings-field">
            <label htmlFor="add-or-api-key">API key</label>
            <input
              id="add-or-api-key"
              className="kern-settings-input"
              type="password"
              autoComplete="off"
              value={openrouterKey}
              aria-describedby="add-or-api-key-hint"
              onChange={(event) => setOpenrouterKey(event.target.value)}
            />
            <p id="add-or-api-key-hint" className="kern-settings-hint">
              {updatingOpenRouter
                ? "Leave blank to keep the current key. Enter a new key to replace it. Write-only; never shown again after save."
                : "Write-only. The key is never shown again after save."}
            </p>
          </div>
          <div className="kern-dialog-actions">
            {editingProvider ? null : (
              <Button
                type="button"
                variant="secondary"
                onClick={() => setStep("choose")}
              >
                Back
              </Button>
            )}
            <Button type="button" variant="secondary" onClick={onDismiss}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save"}
            </Button>
          </div>
        </form>
      ) : null}

      {step === "ollama" ? (
        <form className="kern-settings-stack" onSubmit={submitOllama}>
          <div className="kern-settings-field">
            <label htmlFor="add-ollama-display-name">Display name</label>
            <input
              id="add-ollama-display-name"
              className="kern-settings-input"
              value="Ollama"
              readOnly
            />
          </div>
          <div className="kern-settings-field">
            <label htmlFor="add-ollama-base-url">Base URL</label>
            <input
              id="add-ollama-base-url"
              className="kern-settings-input"
              type="url"
              value={ollamaBaseUrl}
              onChange={(event) => setOllamaBaseUrl(event.target.value)}
            />
          </div>
          <div className="kern-dialog-actions">
            {editingProvider ? null : (
              <Button
                type="button"
                variant="secondary"
                onClick={() => setStep("choose")}
              >
                Back
              </Button>
            )}
            <Button type="button" variant="secondary" onClick={onDismiss}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save"}
            </Button>
          </div>
        </form>
      ) : null}
    </DialogFrame>
  );
}

function humanizeModelId(modelId: string): string {
  const leaf = modelId.includes("/")
    ? modelId.slice(modelId.lastIndexOf("/") + 1)
    : modelId;
  return leaf.replace(/[-_]/g, " ").trim() || modelId;
}

function modelIdSignature(models: ProviderModel[]): string {
  return models
    .map((model) => model.model_id)
    .toSorted((a, b) => a.localeCompare(b))
    .join("\0");
}

function ManageModelsDialog({
  provider,
  csrfToken,
  apiBaseUrl,
  restoreFocusRef,
  listModels,
  addModel,
  removeModel,
  onDismiss,
  onChanged,
  onError,
}: {
  provider: ProviderCard;
  csrfToken: string;
  apiBaseUrl: string;
  restoreFocusRef: RefObject<HTMLElement | null>;
  listModels: typeof listProviderModels;
  addModel: typeof addProviderModel;
  removeModel: typeof removeProviderModel;
  onDismiss: () => void;
  onChanged: () => Promise<void>;
  onError: (message: string) => void;
}) {
  const titleId = useId();
  const descriptionId = useId();
  const initialRef = useRef<HTMLInputElement>(null);
  const [baseline, setBaseline] = useState<ProviderModel[]>([]);
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [modelId, setModelId] = useState("");
  const [supportsChat, setSupportsChat] = useState(true);
  const [supportsEmbedding, setSupportsEmbedding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [discardOpen, setDiscardOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void listModels(provider.provider, {
      baseUrl: apiBaseUrl,
      signal: controller.signal,
    })
      .then((loaded) => {
        setBaseline(loaded);
        setModels(loaded);
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setLocalError(errorMessage(caught, "Could not load models."));
        }
      });
    return () => controller.abort();
  }, [apiBaseUrl, listModels, provider.provider]);

  const dirty =
    modelId.trim().length > 0 ||
    modelIdSignature(models) !== modelIdSignature(baseline);

  function requestClose(): void {
    if (busy) {
      return;
    }
    if (dirty) {
      setDiscardOpen(true);
      return;
    }
    onDismiss();
  }

  function stageModelFromForm(): boolean {
    const normalized = modelId.trim();
    if (!normalized) {
      setLocalError("Model ID is required.");
      return false;
    }
    if (
      models.some(
        (model) => model.model_id.toLowerCase() === normalized.toLowerCase(),
      )
    ) {
      setLocalError("Model already allowed.");
      return false;
    }
    const staged: ProviderModel = {
      provider: provider.provider,
      model_id: normalized,
      display_name: humanizeModelId(normalized),
      supports_chat: supportsChat,
      supports_embedding: supportsEmbedding,
      via_label: `via ${provider.display_name}`,
    };
    setModels((current) =>
      [...current, staged].toSorted((a, b) =>
        a.model_id.localeCompare(b.model_id),
      ),
    );
    setModelId("");
    setSupportsChat(true);
    setSupportsEmbedding(false);
    setLocalError(null);
    return true;
  }

  function onAdd(event: FormEvent): void {
    event.preventDefault();
    stageModelFromForm();
  }

  async function onSaveAndClose(): Promise<void> {
    let draft = models;
    const pending = modelId.trim();
    if (pending) {
      if (
        draft.some(
          (model) => model.model_id.toLowerCase() === pending.toLowerCase(),
        )
      ) {
        setLocalError("Model already allowed.");
        return;
      }
      draft = [
        ...draft,
        {
          provider: provider.provider,
          model_id: pending,
          display_name: humanizeModelId(pending),
          supports_chat: supportsChat,
          supports_embedding: supportsEmbedding,
          via_label: `via ${provider.display_name}`,
        },
      ].toSorted((a, b) => a.model_id.localeCompare(b.model_id));
      setModels(draft);
      setModelId("");
      setSupportsChat(true);
      setSupportsEmbedding(false);
    }

    const baselineIds = new Set(baseline.map((model) => model.model_id));
    const draftIds = new Set(draft.map((model) => model.model_id));
    const toRemove = baseline.filter((model) => !draftIds.has(model.model_id));
    const toAdd = draft.filter((model) => !baselineIds.has(model.model_id));

    if (toRemove.length === 0 && toAdd.length === 0) {
      onDismiss();
      return;
    }

    setBusy(true);
    setLocalError(null);
    try {
      for (const model of toRemove) {
        await removeModel(csrfToken, provider.provider, model.model_id, {
          baseUrl: apiBaseUrl,
        });
      }
      for (const model of toAdd) {
        await addModel(
          csrfToken,
          provider.provider,
          {
            model_id: model.model_id,
            supports_chat: model.supports_chat,
            supports_embedding: model.supports_embedding,
          },
          { baseUrl: apiBaseUrl },
        );
      }
      await onChanged();
      onDismiss();
    } catch (caught: unknown) {
      const message = errorMessage(caught, "Could not save models.");
      setLocalError(message);
      onError(message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <DialogFrame
        open
        titleId={titleId}
        descriptionId={descriptionId}
        initialFocusRef={initialRef}
        restoreFocusRef={restoreFocusRef}
        onDismiss={requestClose}
        panelClassName="kern-dialog-panel--settings"
      >
        <h2 id={titleId} className="kern-dialog-title">
          Manage models — {provider.display_name}
        </h2>
        <p id={descriptionId} className="kern-dialog-body">
          Active models for this provider connection. Discovery catalogs are not
          available yet; add model IDs manually.
        </p>
        {localError ? (
          <div className="kern-settings-callout kern-settings-callout--error">
            <div role="alert">{localError}</div>
          </div>
        ) : null}
        <form className="kern-settings-stack" onSubmit={onAdd}>
          <div className="kern-settings-field">
            <label htmlFor="add-model-id">Add model ID</label>
            <input
              ref={initialRef}
              id="add-model-id"
              className="kern-settings-input"
              value={modelId}
              onChange={(event) => setModelId(event.target.value)}
              placeholder={
                provider.provider === "openrouter"
                  ? "openai/gpt-4o-mini"
                  : "llama3.2"
              }
            />
          </div>
          <label className="kern-settings-radio">
            <input
              type="checkbox"
              checked={supportsChat}
              onChange={(event) => setSupportsChat(event.target.checked)}
            />
            <span>Chat</span>
          </label>
          {provider.supports_embeddings ? (
            <label className="kern-settings-radio">
              <input
                type="checkbox"
                checked={supportsEmbedding}
                onChange={(event) =>
                  setSupportsEmbedding(event.target.checked)
                }
              />
              <span>Embedding</span>
            </label>
          ) : null}
          <div className="kern-dialog-actions">
            <Button type="submit" variant="secondary" disabled={busy}>
              Add
            </Button>
          </div>
        </form>
        <ul className="kern-model-list">
          {models.map((model) => (
            <li key={model.model_id} className="kern-model-row">
              <div>
                <strong>{model.display_name}</strong>
                <p className="kern-settings-hint">
                  Model ID: <code>{model.model_id}</code>
                </p>
                <p className="kern-settings-hint">
                  {model.supports_chat ? (
                    <span className="kern-badge">Chat</span>
                  ) : null}
                  {model.supports_embedding ? (
                    <span className="kern-badge">Embedding</span>
                  ) : null}
                </p>
              </div>
              <button
                type="button"
                className="kern-model-remove"
                aria-label={`Remove ${model.display_name}`}
                disabled={busy}
                onClick={() => {
                  setModels((current) =>
                    current.filter((item) => item.model_id !== model.model_id),
                  );
                  setLocalError(null);
                }}
              >
                <svg
                  className="kern-model-remove-icon"
                  viewBox="0 0 20 20"
                  fill="none"
                  aria-hidden="true"
                >
                  <path
                    d="M7.5 4.5h5M5 6.5h10M8.25 6.5v7.25M11.75 6.5v7.25M7 6.5l.5 8.25h5l.5-8.25"
                    stroke="currentColor"
                    strokeWidth="1.4"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </button>
            </li>
          ))}
        </ul>
        <div className="kern-dialog-actions">
          <Button
            type="button"
            variant="secondary"
            disabled={busy}
            onClick={requestClose}
          >
            Close
          </Button>
          <Button
            type="button"
            disabled={busy}
            onClick={() => {
              void onSaveAndClose();
            }}
          >
            {busy ? "Saving…" : "Save and Close"}
          </Button>
        </div>
      </DialogFrame>
      <ConfirmDialog
        open={discardOpen}
        title="Discard unsaved changes?"
        description="You will lose unsaved model changes if you close without saving."
        confirmLabel="Discard"
        cancelLabel="Keep editing"
        tone="danger"
        onCancel={() => setDiscardOpen(false)}
        onConfirm={() => {
          setDiscardOpen(false);
          onDismiss();
        }}
      />
    </>
  );
}

