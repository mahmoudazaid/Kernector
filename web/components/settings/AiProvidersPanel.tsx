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
  listProviderModels,
  listSystemAiProviders,
  putOllamaProvider,
  putOpenRouterProvider,
  removeProviderModel,
  rotateSystemAiProviderKey,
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
  rotateKey?: typeof rotateSystemAiProviderKey;
  disableProvider?: typeof disableSystemAiProvider;
  listModels?: typeof listProviderModels;
  addModel?: typeof addProviderModel;
  removeModel?: typeof removeProviderModel;
};

type AddStep = "choose" | "openrouter" | "ollama";

const STATUS_LABEL: Record<ProviderCard["status"], string> = {
  configured: "Configured",
  disabled: "Disabled",
  revoked: "Revoked",
  connection_test_unavailable: "Connection test unavailable",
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

export function AiProvidersPanel({
  apiBaseUrl,
  listProviders = listSystemAiProviders,
  saveOpenRouter = putOpenRouterProvider,
  saveOllama = putOllamaProvider,
  rotateKey = rotateSystemAiProviderKey,
  disableProvider = disableSystemAiProvider,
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
  const [manageProvider, setManageProvider] = useState<ProviderCard | null>(
    null,
  );
  const [disableTarget, setDisableTarget] = useState<ProviderCard | null>(null);
  const [rotateTarget, setRotateTarget] = useState<ProviderCard | null>(null);
  const addTriggerRef = useRef<HTMLButtonElement>(null);
  const manageTriggerRef = useRef<HTMLButtonElement | null>(null);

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
          <Button
            ref={addTriggerRef}
            onClick={() => {
              setAddStep("choose");
              setAddOpen(true);
            }}
          >
            Add provider
          </Button>
        </div>
      ) : (
        <div className="kern-provider-grid">
          <div className="kern-provider-toolbar">
            <Button
              ref={addTriggerRef}
              onClick={() => {
                setAddStep("choose");
                setAddOpen(true);
              }}
            >
              Add provider
            </Button>
          </div>
          {providers.map((card) => (
            <article
              key={card.provider}
              className="kern-provider-card"
              aria-label={`${card.display_name} provider`}
            >
              <header className="kern-provider-card-header">
                <h2>{card.display_name}</h2>
                <p className="kern-provider-status" role="status">
                  Status: {STATUS_LABEL[card.status]}
                </p>
              </header>
              <dl className="kern-provider-meta">
                {card.base_url ? (
                  <>
                    <dt>Base URL</dt>
                    <dd>{card.base_url}</dd>
                  </>
                ) : null}
                <dt>Request timeout</dt>
                <dd>{card.request_timeout}s</dd>
                {card.probe_timeout != null ? (
                  <>
                    <dt>Probe timeout</dt>
                    <dd>{card.probe_timeout}s</dd>
                  </>
                ) : null}
                {card.credential_key_hint ? (
                  <>
                    <dt>API key hint</dt>
                    <dd>…{card.credential_key_hint}</dd>
                  </>
                ) : null}
                <dt>Allowed models</dt>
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
                  onClick={() => {
                    setAddStep(card.provider);
                    setAddOpen(true);
                  }}
                >
                  Edit connection
                </Button>
                {card.provider === "openrouter" ? (
                  <Button
                    variant="secondary"
                    onClick={() => setRotateTarget(card)}
                  >
                    Rotate key
                  </Button>
                ) : null}
                <Button
                  variant="secondary"
                  disabled={card.status === "disabled"}
                  onClick={() => setDisableTarget(card)}
                >
                  Disable
                </Button>
              </div>
            </article>
          ))}
        </div>
      )}

      <AddProviderDialog
        open={addOpen}
        step={addStep}
        setStep={setAddStep}
        configuredIds={configuredIds}
        restoreFocusRef={addTriggerRef}
        onDismiss={() => {
          setAddOpen(false);
          setAddStep("choose");
        }}
        onSaved={async () => {
          setAddOpen(false);
          setAddStep("choose");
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

      <RotateKeyDialog
        open={rotateTarget !== null}
        provider={rotateTarget}
        csrfToken={csrf}
        apiBaseUrl={apiBaseUrl}
        rotateKey={rotateKey}
        onDismiss={() => setRotateTarget(null)}
        onSaved={async () => {
          setRotateTarget(null);
          setError(null);
          await reload();
        }}
        onError={setError}
      />
    </div>
  );
}

function AddProviderDialog({
  open,
  step,
  setStep,
  configuredIds,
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
  const [openrouterTimeout, setOpenrouterTimeout] = useState("60");
  const [ollamaBaseUrl, setOllamaBaseUrl] = useState("http://localhost:11434");
  const [ollamaTimeout, setOllamaTimeout] = useState("60");
  const [ollamaProbe, setOllamaProbe] = useState("5");
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setOpenrouterKey("");
      setLocalError(null);
      setBusy(false);
    }
  }, [open]);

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
          request_timeout: Number(openrouterTimeout),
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
          request_timeout: Number(ollamaTimeout),
          probe_timeout: Number(ollamaProbe),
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
        {step === "choose"
          ? "Add provider"
          : step === "openrouter"
            ? "Connect OpenRouter"
            : "Connect Ollama"}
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
              Write-only. The key is never shown again after save.
            </p>
          </div>
          <div className="kern-settings-field">
            <label htmlFor="add-or-timeout">Request timeout (seconds)</label>
            <input
              id="add-or-timeout"
              className="kern-settings-input"
              type="number"
              min={1}
              step={1}
              value={openrouterTimeout}
              onChange={(event) => setOpenrouterTimeout(event.target.value)}
            />
          </div>
          <div className="kern-dialog-actions">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setStep("choose")}
            >
              Back
            </Button>
            <Button type="button" variant="secondary" onClick={onDismiss}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save provider"}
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
          <div className="kern-settings-field">
            <label htmlFor="add-ollama-timeout">Request timeout (seconds)</label>
            <input
              id="add-ollama-timeout"
              className="kern-settings-input"
              type="number"
              min={1}
              step={1}
              value={ollamaTimeout}
              onChange={(event) => setOllamaTimeout(event.target.value)}
            />
          </div>
          <div className="kern-settings-field">
            <label htmlFor="add-ollama-probe">Probe timeout (seconds)</label>
            <input
              id="add-ollama-probe"
              className="kern-settings-input"
              type="number"
              min={1}
              step={1}
              value={ollamaProbe}
              onChange={(event) => setOllamaProbe(event.target.value)}
            />
          </div>
          <div className="kern-dialog-actions">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setStep("choose")}
            >
              Back
            </Button>
            <Button type="button" variant="secondary" onClick={onDismiss}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save provider"}
            </Button>
          </div>
        </form>
      ) : null}
    </DialogFrame>
  );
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
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [modelId, setModelId] = useState("");
  const [supportsChat, setSupportsChat] = useState(true);
  const [supportsEmbedding, setSupportsEmbedding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void listModels(provider.provider, {
      baseUrl: apiBaseUrl,
      signal: controller.signal,
    })
      .then(setModels)
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setLocalError(errorMessage(caught, "Could not load models."));
        }
      });
    return () => controller.abort();
  }, [apiBaseUrl, listModels, provider.provider]);

  async function onAdd(event: FormEvent): Promise<void> {
    event.preventDefault();
    const normalized = modelId.trim();
    if (!normalized) {
      setLocalError("Model ID is required.");
      return;
    }
    setBusy(true);
    setLocalError(null);
    try {
      const created = await addModel(
        csrfToken,
        provider.provider,
        {
          model_id: normalized,
          supports_chat: supportsChat,
          supports_embedding: supportsEmbedding,
        },
        { baseUrl: apiBaseUrl },
      );
      setModels((current) =>
        [...current, created].toSorted((a, b) =>
          a.model_id.localeCompare(b.model_id),
        ),
      );
      setModelId("");
      await onChanged();
    } catch (caught: unknown) {
      const message = errorMessage(caught, "Could not add model.");
      setLocalError(message);
      onError(message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <DialogFrame
      open
      titleId={titleId}
      descriptionId={descriptionId}
      initialFocusRef={initialRef}
      restoreFocusRef={restoreFocusRef}
      onDismiss={onDismiss}
      panelClassName="kern-dialog-panel--settings"
    >
      <h2 id={titleId} className="kern-dialog-title">
        Manage models — {provider.display_name}
      </h2>
      <p id={descriptionId} className="kern-dialog-body">
        Allowed models for this provider connection. Discovery catalogs are not
        available yet; add model IDs manually.
      </p>
      {localError ? (
        <div className="kern-settings-callout kern-settings-callout--error">
          <div role="alert">{localError}</div>
        </div>
      ) : null}
      <ul className="kern-model-list">
        {models.map((model) => (
          <li key={model.model_id} className="kern-model-row">
            <div>
              <strong>{model.display_name}</strong>
              <p className="kern-settings-hint">
                Model ID: <code>{model.model_id}</code>
              </p>
              <p className="kern-settings-hint">
                <span className="kern-badge">{model.via_label}</span>
                {model.supports_chat ? (
                  <span className="kern-badge">Chat</span>
                ) : null}
                {model.supports_embedding ? (
                  <span className="kern-badge">Embedding</span>
                ) : null}
              </p>
            </div>
            <Button
              variant="secondary"
              onClick={() => {
                void removeModel(csrfToken, provider.provider, model.model_id, {
                  baseUrl: apiBaseUrl,
                })
                  .then(async () => {
                    setModels((current) =>
                      current.filter((item) => item.model_id !== model.model_id),
                    );
                    await onChanged();
                  })
                  .catch((caught: unknown) => {
                    const message = errorMessage(
                      caught,
                      "Could not remove model.",
                    );
                    setLocalError(message);
                    onError(message);
                  });
              }}
            >
              Remove from allowed models
            </Button>
          </li>
        ))}
      </ul>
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
              onChange={(event) => setSupportsEmbedding(event.target.checked)}
            />
            <span>Embedding</span>
          </label>
        ) : null}
        <div className="kern-dialog-actions">
          <Button type="button" variant="secondary" onClick={onDismiss}>
            Close
          </Button>
          <Button type="submit" disabled={busy}>
            {busy ? "Adding…" : "Add model"}
          </Button>
        </div>
      </form>
    </DialogFrame>
  );
}

function RotateKeyDialog({
  open,
  provider,
  csrfToken,
  apiBaseUrl,
  rotateKey,
  onDismiss,
  onSaved,
  onError,
}: {
  open: boolean;
  provider: ProviderCard | null;
  csrfToken: string;
  apiBaseUrl: string;
  rotateKey: typeof rotateSystemAiProviderKey;
  onDismiss: () => void;
  onSaved: () => Promise<void>;
  onError: (message: string) => void;
}) {
  const titleId = useId();
  const descriptionId = useId();
  const initialRef = useRef<HTMLInputElement>(null);
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setApiKey("");
      setLocalError(null);
    }
  }, [open]);

  useEffect(() => {
    return () => {
      setApiKey("");
    };
  }, []);

  return (
    <DialogFrame
      open={open}
      titleId={titleId}
      descriptionId={descriptionId}
      initialFocusRef={initialRef}
      onDismiss={onDismiss}
      panelClassName="kern-dialog-panel--settings"
    >
      <h2 id={titleId} className="kern-dialog-title">
        Rotate API key
      </h2>
      <p id={descriptionId} className="kern-dialog-body">
        Replace the stored {provider?.display_name ?? "provider"} credential.
        The previous key is never shown.
      </p>
      {localError ? (
        <div className="kern-settings-callout kern-settings-callout--error">
          <div role="alert">{localError}</div>
        </div>
      ) : null}
      <form
        className="kern-settings-stack"
        onSubmit={(event) => {
          event.preventDefault();
          if (!provider) {
            return;
          }
          setBusy(true);
          setLocalError(null);
          void rotateKey(csrfToken, provider.provider, apiKey.trim(), {
            baseUrl: apiBaseUrl,
          })
            .then(async () => {
              setApiKey("");
              await onSaved();
            })
            .catch((caught: unknown) => {
              const message = errorMessage(caught, "Could not rotate key.");
              setLocalError(message);
              onError(message);
            })
            .finally(() => setBusy(false));
        }}
      >
        <div className="kern-settings-field">
          <label htmlFor="rotate-api-key">New API key</label>
          <input
            ref={initialRef}
            id="rotate-api-key"
            className="kern-settings-input"
            type="password"
            autoComplete="off"
            value={apiKey}
            onChange={(event) => setApiKey(event.target.value)}
          />
        </div>
        <div className="kern-dialog-actions">
          <Button type="button" variant="secondary" onClick={onDismiss}>
            Cancel
          </Button>
          <Button type="submit" disabled={busy || !apiKey.trim()}>
            {busy ? "Saving…" : "Rotate key"}
          </Button>
        </div>
      </form>
    </DialogFrame>
  );
}
