"use client";

import {
  useEffect,
  useId,
  useMemo,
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
  active: "Active",
  disabled: "Disabled",
  revoked: "Revoked",
  connection_test_unavailable: "Unavailable",
};

function statusClassName(status: ProviderCard["status"]): string {
  if (status === "active") {
    return "kern-source-status";
  }
  if (status === "connection_test_unavailable") {
    return "kern-source-status is-setup";
  }
  return "kern-source-status is-muted";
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
  const [editProvider, setEditProvider] = useState<ProviderCard | null>(null);
  const [disableTarget, setDisableTarget] = useState<ProviderCard | null>(null);
  const addTriggerRef = useRef<HTMLButtonElement>(null);
  const editTriggerRef = useRef<HTMLButtonElement | null>(null);

  function openAddProvider(): void {
    setAddStep("choose");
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
                  {card.status === "active" ||
                  card.status === "disabled" ? (
                    <button
                      type="button"
                      className={[
                        "kern-switch",
                        card.status === "active" ? "is-on" : "",
                      ]
                        .filter(Boolean)
                        .join(" ")}
                      role="switch"
                      aria-checked={card.status === "active"}
                      aria-label={`${card.display_name} active`}
                      onClick={() => {
                        if (card.status === "active") {
                          setDisableTarget(card);
                          return;
                        }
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
                      <span className="kern-switch-track" aria-hidden="true">
                        <span className="kern-switch-thumb" />
                      </span>
                    </button>
                  ) : (
                    <span
                      className={statusClassName(card.status)}
                      role="status"
                    >
                      {STATUS_LABEL[card.status]}
                    </span>
                  )}
                </header>
                <dl className="kern-provider-meta">
                  <dt>Active models</dt>
                  <dd>{card.allowed_model_count}</dd>
                </dl>
                <div className="kern-provider-actions">
                  <Button
                    variant="secondary"
                    onClick={(event) => {
                      editTriggerRef.current = event.currentTarget;
                      setEditProvider(card);
                    }}
                  >
                    Edit
                  </Button>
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

      {editProvider ? (
        <EditProviderDialog
          provider={editProvider}
          csrfToken={csrf}
          apiBaseUrl={apiBaseUrl}
          restoreFocusRef={editTriggerRef}
          listModels={listModels}
          addModel={addModel}
          removeModel={removeModel}
          saveOpenRouter={saveOpenRouter}
          saveOllama={saveOllama}
          onDismiss={() => setEditProvider(null)}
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
  const [openrouterDisplayName, setOpenrouterDisplayName] =
    useState("OpenRouter");
  const [openrouterBaseUrl, setOpenrouterBaseUrl] = useState("");
  const [ollamaDisplayName, setOllamaDisplayName] = useState("Ollama");
  const [ollamaBaseUrl, setOllamaBaseUrl] = useState("http://localhost:11434");
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const updatingOpenRouter =
    step === "openrouter" && configuredIds.has("openrouter");
  const dialogTitle =
    step === "choose"
      ? "Add provider"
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
    setOpenrouterDisplayName("OpenRouter");
    setOpenrouterBaseUrl("");
    setOllamaDisplayName("Ollama");
    setOllamaBaseUrl("http://localhost:11434");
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
          display_name: openrouterDisplayName.trim() || "OpenRouter",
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
          display_name: ollamaDisplayName.trim() || "Ollama",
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
              value={openrouterDisplayName}
              onChange={(event) => setOpenrouterDisplayName(event.target.value)}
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
              value={ollamaDisplayName}
              onChange={(event) => setOllamaDisplayName(event.target.value)}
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

function EditProviderDialog({
  provider,
  csrfToken,
  apiBaseUrl,
  restoreFocusRef,
  listModels,
  addModel,
  removeModel,
  saveOpenRouter,
  saveOllama,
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
  saveOpenRouter: typeof putOpenRouterProvider;
  saveOllama: typeof putOllamaProvider;
  onDismiss: () => void;
  onChanged: () => Promise<void>;
  onError: (message: string) => void;
}) {
  const titleId = useId();
  const descriptionId = useId();
  const initialRef = useRef<HTMLInputElement>(null);
  const [displayName, setDisplayName] = useState(provider.display_name);
  const [baseUrl, setBaseUrl] = useState(provider.base_url ?? "");
  const [apiKey, setApiKey] = useState("");
  const [replacingApiKey, setReplacingApiKey] = useState(false);
  const [baseline, setBaseline] = useState<ProviderModel[]>([]);
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [modelId, setModelId] = useState("");
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [discardOpen, setDiscardOpen] = useState(false);
  const hasStoredApiKey =
    provider.provider === "openrouter" &&
    (Boolean(provider.credential_key_hint) ||
      provider.credential_status === "active");

  useEffect(() => {
    setDisplayName(provider.display_name);
    setBaseUrl(provider.base_url ?? "");
    setApiKey("");
    setReplacingApiKey(false);
  }, [provider]);

  useEffect(() => {
    const controller = new AbortController();
    void listModels(provider.provider, {
      baseUrl: apiBaseUrl,
      signal: controller.signal,
    })
      .then((loaded) => {
        setBaseline(loaded);
        // Catalog discovery may include disabled rows; only enabled rows are allowlisted.
        setModels(loaded.filter((model) => model.enabled));
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setLocalError(errorMessage(caught, "Could not load models."));
        }
      });
    return () => controller.abort();
  }, [apiBaseUrl, listModels, provider.provider]);

  useEffect(() => {
    return () => {
      setApiKey("");
      setReplacingApiKey(false);
    };
  }, []);

  const apiKeyDirty =
    provider.provider === "openrouter" && apiKey.trim().length > 0;

  const connectionDirty =
    displayName.trim() !== provider.display_name.trim() ||
    (baseUrl.trim() || "") !== (provider.base_url ?? "").trim() ||
    apiKeyDirty;

  const allowedBaseline = useMemo(
    () => baseline.filter((model) => model.enabled),
    [baseline],
  );

  const modelsDirty =
    modelId.trim().length > 0 ||
    modelIdSignature(models) !== modelIdSignature(allowedBaseline);

  const dirty = connectionDirty || modelsDirty;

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

  function stageAllowlistedModel(normalized: string): ProviderModel {
    const discovered = baseline.find(
      (model) =>
        model.model_id.toLowerCase() === normalized.toLowerCase() &&
        !model.enabled,
    );
    if (discovered) {
      return { ...discovered, enabled: true };
    }
    return {
      provider: provider.provider,
      model_id: normalized,
      display_name: humanizeModelId(normalized),
      supports_chat: false,
      supports_embedding: false,
      capability_status: "unverified",
      enabled: true,
      updated_at: new Date().toISOString(),
      via_label: `via ${provider.display_name}`,
    };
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
    const staged = stageAllowlistedModel(normalized);
    setModels((current) =>
      [...current, staged].toSorted((a, b) =>
        a.model_id.localeCompare(b.model_id),
      ),
    );
    setModelId("");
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
      const stagedPending = stageAllowlistedModel(pending);
      draft = [...draft, stagedPending].toSorted((a, b) =>
        a.model_id.localeCompare(b.model_id),
      );
      setModels(draft);
      setModelId("");
    }

    const baselineIds = new Set(
      allowedBaseline.map((model) => model.model_id),
    );
    const draftIds = new Set(draft.map((model) => model.model_id));
    const toRemove = allowedBaseline.filter(
      (model) => !draftIds.has(model.model_id),
    );
    const toAdd = draft.filter((model) => !baselineIds.has(model.model_id));
    const modelsChanged = toRemove.length > 0 || toAdd.length > 0;

    if (!connectionDirty && !modelsChanged) {
      onDismiss();
      return;
    }

    setBusy(true);
    setLocalError(null);
    try {
      if (connectionDirty) {
        if (provider.provider === "openrouter") {
          if (!hasStoredApiKey && !apiKey.trim()) {
            setLocalError("API key is required.");
            setBusy(false);
            return;
          }
          await saveOpenRouter(
            csrfToken,
            {
              display_name: displayName.trim() || "OpenRouter",
              base_url: baseUrl.trim() || null,
              api_key: apiKeyDirty ? apiKey.trim() : null,
            },
            { baseUrl: apiBaseUrl },
          );
          setApiKey("");
          setReplacingApiKey(false);
        } else {
          await saveOllama(
            csrfToken,
            {
              display_name: displayName.trim() || "Ollama",
              base_url: baseUrl.trim() || null,
            },
            { baseUrl: apiBaseUrl },
          );
        }
      }
      for (const model of toRemove) {
        await removeModel(csrfToken, provider.provider, model.model_id, {
          baseUrl: apiBaseUrl,
        });
      }
      for (const model of toAdd) {
        await addModel(
          csrfToken,
          provider.provider,
          { model_id: model.model_id },
          { baseUrl: apiBaseUrl },
        );
      }
      await onChanged();
      onDismiss();
    } catch (caught: unknown) {
      const message = errorMessage(caught, "Could not save provider.");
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
          Edit {provider.display_name}
        </h2>
        <p id={descriptionId} className="kern-dialog-body">
          Update connection details and active models for this provider.
        </p>
        {localError ? (
          <div className="kern-settings-callout kern-settings-callout--error">
            <div role="alert">{localError}</div>
          </div>
        ) : null}

        <fieldset className="kern-settings-fieldset">
          <legend>Connection</legend>
          <div className="kern-settings-field">
            <label htmlFor="edit-provider-display-name">Display name</label>
            <input
              ref={initialRef}
              id="edit-provider-display-name"
              className="kern-settings-input"
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </div>
          <div className="kern-settings-field">
            <label htmlFor="edit-provider-base-url">Base URL</label>
            <input
              id="edit-provider-base-url"
              className="kern-settings-input"
              type="url"
              value={baseUrl}
              onChange={(event) => setBaseUrl(event.target.value)}
            />
          </div>
          {provider.provider === "openrouter" ? (
            <div className="kern-settings-field">
              <span id="edit-provider-api-key-label">API key</span>
              {hasStoredApiKey && !replacingApiKey ? (
                <>
                  <div className="kern-credential-mask-field">
                    <p
                      className="kern-settings-input kern-credential-mask"
                      aria-label="Current API key stored"
                    >
                      <span
                        className="kern-credential-mask__hash"
                        aria-hidden="true"
                      >
                        ****************
                      </span>
                    </p>
                    <button
                      type="button"
                      className="kern-credential-mask__action"
                      aria-label="Replace API key"
                      disabled={busy}
                      onClick={() => {
                        setReplacingApiKey(true);
                        setApiKey("");
                        setLocalError(null);
                      }}
                    >
                      <svg
                        className="kern-credential-mask__action-icon"
                        viewBox="0 0 16 16"
                        aria-hidden="true"
                        focusable="false"
                      >
                        <path
                          d="M11.3 2.3a1.2 1.2 0 0 1 1.7 1.7L5.8 11.2 3 12l.8-2.8 7.5-6.9Z"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="1.4"
                          strokeLinejoin="round"
                        />
                      </svg>
                    </button>
                  </div>
                  <p
                    id="edit-provider-api-key-hint"
                    className="kern-settings-hint"
                  >
                    {apiKey.trim()
                      ? "New key ready. Saved only when you click Save and Close."
                      : "Stored write-only. Never shown in full."}
                  </p>
                </>
              ) : (
                <>
                  <div className="kern-credential-mask-field">
                    <input
                      id="edit-provider-api-key"
                      className="kern-settings-input kern-credential-mask-input"
                      type="password"
                      autoComplete="off"
                      value={apiKey}
                      aria-labelledby="edit-provider-api-key-label"
                      aria-describedby="edit-provider-api-key-hint"
                      onChange={(event) => setApiKey(event.target.value)}
                    />
                    {hasStoredApiKey ? (
                      <div className="kern-credential-mask__actions">
                        <button
                          type="button"
                          className="kern-credential-mask__action"
                          aria-label="Confirm new API key"
                          disabled={busy || !apiKey.trim()}
                          onClick={() => {
                            setReplacingApiKey(false);
                            setLocalError(null);
                          }}
                        >
                          <svg
                            className="kern-credential-mask__action-icon"
                            viewBox="0 0 16 16"
                            aria-hidden="true"
                            focusable="false"
                          >
                            <path
                              d="M3.5 8.2 6.4 11l6.1-6.6"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.6"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </button>
                        <button
                          type="button"
                          className="kern-credential-mask__action"
                          aria-label="Cancel API key replace"
                          disabled={busy}
                          onClick={() => {
                            setReplacingApiKey(false);
                            setApiKey("");
                            setLocalError(null);
                          }}
                        >
                          <svg
                            className="kern-credential-mask__action-icon"
                            viewBox="0 0 16 16"
                            aria-hidden="true"
                            focusable="false"
                          >
                            <path
                              d="M4.5 4.5 11.5 11.5M11.5 4.5 4.5 11.5"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.6"
                              strokeLinecap="round"
                            />
                          </svg>
                        </button>
                      </div>
                    ) : null}
                  </div>
                  <p
                    id="edit-provider-api-key-hint"
                    className="kern-settings-hint"
                  >
                    {hasStoredApiKey
                      ? "Paste the new key, then confirm with the save icon. Saved only when you click Save and Close."
                      : "Required to use this provider. Write-only; never shown again after save."}
                  </p>
                </>
              )}
            </div>
          ) : null}
        </fieldset>

        <fieldset className="kern-settings-fieldset">
          <legend>Models</legend>
          <form className="kern-settings-stack" onSubmit={onAdd}>
            <div className="kern-settings-field">
              <label htmlFor="add-model-id">Add model ID</label>
              <div className="kern-settings-input-row">
                <input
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
                <Button type="submit" variant="secondary" disabled={busy}>
                  Add
                </Button>
              </div>
            </div>
            <p className="kern-settings-hint">
              Press Enter or Add to add. Capabilities are verified by the
              backend from provider metadata.
            </p>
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
                    {model.capability_status === "unverified" ? (
                      <span className="kern-badge">Unverified</span>
                    ) : null}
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
        </fieldset>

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
        description="You will lose unsaved connection or model changes if you close without saving."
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

