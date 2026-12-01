"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent as ReactKeyboardEvent,
  type RefObject,
  type SubmitEvent,
} from "react";
import { LoadingState } from "@/components/states/LoadingState";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { DialogFrame } from "@/components/ui/DialogFrame";
import { Loader } from "@/components/ui/Loader";
import { ApiError } from "@/lib/api/errors";
import {
  connectAiProvider,
  disableSystemAiProvider,
  enableSystemAiProvider,
  listEligibleProviderModels,
  listProviderModels,
  listSystemAiProviders,
  rediscoverProviderModels,
  refreshProviderModels,
  setProviderModelEnabled,
  updateAiConnection,
  type CatalogRefreshHealth,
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
import { formatTimestamp } from "@/lib/format/timestamp";

export type AiProvidersPanelProps = {
  apiBaseUrl: string;
  listProviders?: (
    options: SystemAiProvidersApiOptions,
  ) => Promise<ProviderCard[]>;
  connectProvider?: typeof connectAiProvider;
  updateConnection?: typeof updateAiConnection;
  rediscoverModels?: typeof rediscoverProviderModels;
  refreshModels?: typeof refreshProviderModels;
  listModels?: typeof listProviderModels;
  listEligibleModels?: typeof listEligibleProviderModels;
  setModelEnabled?: typeof setProviderModelEnabled;
  disableProvider?: typeof disableSystemAiProvider;
  enableProvider?: typeof enableSystemAiProvider;
};

type ConnectionTab = "connection" | "models";
type ModelListFilter = "all" | "chat" | "embedding" | "allowed";

const STATUS_LABEL: Record<ProviderCard["status"], string> = {
  active: "Active",
  disabled: "Disabled",
  revoked: "Revoked",
  connection_test_unavailable: "Unavailable",
};

const MODEL_FILTER_OPTIONS: ReadonlyArray<{
  value: ModelListFilter;
  label: string;
}> = [
  { value: "all", label: "All models" },
  { value: "chat", label: "Chat" },
  { value: "embedding", label: "Embedding" },
  { value: "allowed", label: "Allowed" },
];

const AI_CONNECTION_PANEL_CLASS =
  "kern-dialog-panel--settings kern-dialog-panel--ai-connection";

function statusClassName(status: ProviderCard["status"]): string {
  if (status === "active") {
    return "kern-source-status";
  }
  if (status === "connection_test_unavailable") {
    return "kern-source-status is-setup";
  }
  return "kern-source-status is-muted";
}

function catalogHealthClassName(
  health: CatalogRefreshHealth | null | undefined,
): string {
  if (health === "stale" || health === "unavailable") {
    return "kern-source-status is-setup";
  }
  return "kern-source-status";
}

function errorMessage(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError) {
    if (caught.status === 503) {
      return "System AI settings are temporarily unavailable.";
    }
    const detail = (caught.detail || caught.title || "").toLowerCase();
    if (
      caught.status === 409 &&
      detail.includes("defaults") &&
      (detail.includes("disabling") || detail.includes("disable"))
    ) {
      return "Change the Chat or Embedding default before disabling this model.";
    }
    return caught.detail || caught.title || fallback;
  }
  return fallback;
}

function catalogRefreshNeedsAttention(card: ProviderCard): boolean {
  return (
    card.catalog_refresh_health === "unavailable" ||
    card.catalog_refresh_health === "stale"
  );
}

function formatRefreshTimestamp(value: string | null | undefined): string | null {
  if (!value) {
    return null;
  }
  return formatTimestamp(value);
}

export function AiProvidersPanel({
  apiBaseUrl,
  listProviders = listSystemAiProviders,
  connectProvider = connectAiProvider,
  updateConnection = updateAiConnection,
  rediscoverModels = rediscoverProviderModels,
  refreshModels = refreshProviderModels,
  listModels = listProviderModels,
  listEligibleModels = listEligibleProviderModels,
  setModelEnabled = setProviderModelEnabled,
  disableProvider = disableSystemAiProvider,
  enableProvider = enableSystemAiProvider,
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
  const [editProvider, setEditProvider] = useState<ProviderCard | null>(null);
  const [disableTarget, setDisableTarget] = useState<ProviderCard | null>(null);
  const [retryingProvider, setRetryingProvider] =
    useState<SystemAiProviderId | null>(null);
  const addTriggerRef = useRef<HTMLButtonElement>(null);
  const editTriggerRef = useRef<HTMLButtonElement | null>(null);

  async function reload(signal?: AbortSignal): Promise<void> {
    const cards = await listProviders({ baseUrl: apiBaseUrl, signal });
    setProviders(cards);
  }

  async function afterConnection(card: ProviderCard): Promise<void> {
    setError(null);
    await reload();
    if (
      card.models_discovery_status === "unavailable" ||
      catalogRefreshNeedsAttention(card)
    ) {
      setProviders((current) =>
        current.map((item) =>
          item.provider === card.provider ? { ...item, ...card } : item,
        ),
      );
    }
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

  if (loading) {
    return (
      <div aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading AI providers" />
        </div>
      </div>
    );
  }

  const csrf = auth.csrfToken;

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

      {providers.length === 0 ? (
        <div className="kern-settings-empty" role="status">
          <p>No AI providers configured</p>
          <Button
            ref={addTriggerRef}
            onClick={() => {
              setError(null);
              setAddOpen(true);
            }}
          >
            Add
          </Button>
        </div>
      ) : (
        <div className="kern-provider-list">
          <div className="kern-provider-toolbar">
            <Button
              ref={addTriggerRef}
              onClick={() => {
                setError(null);
                setAddOpen(true);
              }}
            >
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
                <dl className="kern-provider-meta kern-provider-meta--split">
                  <div>
                    <dt>Available models</dt>
                    <dd>{card.available_model_count}</dd>
                  </div>
                  <div>
                    <dt>Active models</dt>
                    <dd>{card.allowed_model_count}</dd>
                  </div>
                </dl>
                {card.models_discovery_status === "unavailable" ||
                catalogRefreshNeedsAttention(card) ? (
                  <div className="kern-settings-callout" role="status">
                    <p>
                      {catalogRefreshNeedsAttention(card)
                        ? "Model catalog refresh failed. Verified models keep last-known-good evidence."
                        : "Models could not be loaded"}
                    </p>
                    <Button
                      variant="secondary"
                      disabled={retryingProvider === card.provider}
                      onClick={() => {
                        setRetryingProvider(card.provider);
                        const retry =
                          card.provider === "openrouter"
                            ? refreshModels(csrf, card.provider, {
                                baseUrl: apiBaseUrl,
                              })
                            : rediscoverModels(csrf, card.provider, {
                                baseUrl: apiBaseUrl,
                              });
                        void retry
                          .then(async () => {
                            setError(null);
                            await reload();
                          })
                          .catch((caught: unknown) => {
                            setError(
                              errorMessage(
                                caught,
                                "Could not reload models.",
                              ),
                            );
                          })
                          .finally(() => setRetryingProvider(null));
                      }}
                    >
                      Retry
                    </Button>
                  </div>
                ) : null}
                <div className="kern-provider-actions">
                  <Button
                    variant="secondary"
                    onClick={(event) => {
                      editTriggerRef.current = event.currentTarget;
                      setError(null);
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

      <ConnectionDialog
        open={addOpen}
        mode="add"
        restoreFocusRef={addTriggerRef}
        csrfToken={csrf}
        apiBaseUrl={apiBaseUrl}
        connectProvider={connectProvider}
        updateConnection={updateConnection}
        refreshModels={refreshModels}
        listModels={listModels}
        listEligibleModels={listEligibleModels}
        listProviders={listProviders}
        setModelEnabled={setModelEnabled}
        onDismiss={() => setAddOpen(false)}
        onConnected={afterConnection}
      />

      {editProvider ? (
        <ConnectionDialog
          open
          mode="edit"
          provider={editProvider}
          restoreFocusRef={editTriggerRef}
          csrfToken={csrf}
          apiBaseUrl={apiBaseUrl}
          connectProvider={connectProvider}
          updateConnection={updateConnection}
          refreshModels={refreshModels}
          listModels={listModels}
          listEligibleModels={listEligibleModels}
          listProviders={listProviders}
          setModelEnabled={setModelEnabled}
          onDismiss={() => setEditProvider(null)}
          onConnected={afterConnection}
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

function ConnectionDialog({
  open,
  mode,
  provider,
  restoreFocusRef,
  csrfToken,
  apiBaseUrl,
  connectProvider,
  updateConnection,
  refreshModels,
  listModels,
  listEligibleModels,
  listProviders,
  setModelEnabled,
  onDismiss,
  onConnected,
}: {
  open: boolean;
  mode: "add" | "edit";
  provider?: ProviderCard;
  restoreFocusRef: RefObject<HTMLElement | null>;
  csrfToken: string;
  apiBaseUrl: string;
  connectProvider: typeof connectAiProvider;
  updateConnection: typeof updateAiConnection;
  refreshModels: typeof refreshProviderModels;
  listModels: typeof listProviderModels;
  listEligibleModels: typeof listEligibleProviderModels;
  listProviders: (
    options: SystemAiProvidersApiOptions,
  ) => Promise<ProviderCard[]>;
  setModelEnabled: typeof setProviderModelEnabled;
  onDismiss: () => void;
  onConnected: (card: ProviderCard) => Promise<void>;
}) {
  const titleId = useId();
  const descriptionId = useId();
  const connectionTabId = useId();
  const modelsTabId = useId();
  const connectionPanelId = useId();
  const modelsPanelId = useId();
  const refreshIconId = useId();
  const initialRef = useRef<HTMLInputElement>(null);
  const modelsTabRef = useRef<HTMLButtonElement>(null);
  const [tab, setTab] = useState<ConnectionTab>("connection");
  const [displayName, setDisplayName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [replacingApiKey, setReplacingApiKey] = useState(false);
  const [pendingApiKeyConfirmed, setPendingApiKeyConfirmed] = useState(false);
  const [connectedCard, setConnectedCard] = useState<ProviderCard | null>(
    mode === "edit" ? (provider ?? null) : null,
  );
  const [connecting, setConnecting] = useState(false);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [modelQuery, setModelQuery] = useState("");
  const [modelFilter, setModelFilter] = useState<ModelListFilter>("all");
  const [refreshingModels, setRefreshingModels] = useState(false);
  const [refreshStatus, setRefreshStatus] = useState<string | null>(null);
  const [togglingModelId, setTogglingModelId] = useState<string | null>(null);
  const modelsRef = useRef<ProviderModel[]>([]);
  modelsRef.current = models;
  const modelsEnabled = mode === "edit" || connectedCard !== null;
  const activeProviderId =
    connectedCard?.provider ?? provider?.provider ?? null;
  const cardForCredential = connectedCard ?? provider ?? null;
  const hasStoredApiKey = Boolean(
    cardForCredential &&
      (cardForCredential.credential_key_hint ||
        cardForCredential.credential_status === "active"),
  );
  const supportsCatalogRefresh = activeProviderId === "openrouter";
  const lastSuccessfulRefresh = formatRefreshTimestamp(
    connectedCard?.catalog_refresh_succeeded_at ??
      provider?.catalog_refresh_succeeded_at,
  );
  const dialogBusy = connecting || modelsLoading || refreshingModels;
  const dialogBusyLabel = connecting
    ? "Connecting"
    : refreshingModels
      ? "Refreshing models"
      : "Loading models";

  useEffect(() => {
    if (!open) {
      return;
    }
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, [open]);

  useEffect(() => {
    if (!open) {
      setApiKey("");
      setReplacingApiKey(false);
      setPendingApiKeyConfirmed(false);
      setConnectionError(null);
      setConnecting(false);
      setModels([]);
      setModelsError(null);
      setModelsLoading(false);
      setModelQuery("");
      setModelFilter("all");
      setRefreshingModels(false);
      setRefreshStatus(null);
      setTogglingModelId(null);
      setTab("connection");
      setConnectedCard(mode === "edit" ? (provider ?? null) : null);
      return;
    }
    setDisplayName(provider?.display_name ?? "");
    setBaseUrl(provider?.base_url ?? "");
    setApiKey("");
    setReplacingApiKey(false);
    setPendingApiKeyConfirmed(false);
    setConnectionError(null);
    setRefreshStatus(null);
    setTogglingModelId(null);
    setModelFilter("all");
    setTab("connection");
    setConnectedCard(mode === "edit" ? (provider ?? null) : null);
    setModels([]);
    setModelsError(null);
    setModelQuery("");
  }, [open, provider, mode]);

  useEffect(() => {
    return () => {
      setApiKey("");
      setReplacingApiKey(false);
      setPendingApiKeyConfirmed(false);
    };
  }, []);

  useEffect(() => {
    if (!open || !modelsEnabled || !activeProviderId || tab !== "models") {
      return;
    }
    const controller = new AbortController();
    // After Connect prefetches models, keep the dialog on the list — do not
    // flash a second loader when the Models tab opens with rows already ready.
    const showLoader = modelsRef.current.length === 0;
    if (showLoader) {
      setModelsLoading(true);
    }
    setModelsError(null);
    void listModels(activeProviderId, {
      baseUrl: apiBaseUrl,
      signal: controller.signal,
    })
      .then((loaded) => {
        // Complete diagnostics: enabled and disabled catalog rows.
        setModels(loaded);
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setModelsError(errorMessage(caught, "Could not load models."));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setModelsLoading(false);
        }
      });
    return () => controller.abort();
  }, [
    open,
    modelsEnabled,
    activeProviderId,
    tab,
    apiBaseUrl,
    listModels,
    connectedCard?.allowed_model_count,
    connectedCard?.models_discovery_status,
    connectedCard?.catalog_refresh_health,
    connectedCard?.catalog_refresh_succeeded_at,
  ]);

  async function reloadModelsList(): Promise<void> {
    if (!activeProviderId) {
      return;
    }
    setModelsLoading(true);
    setModelsError(null);
    try {
      const loaded = await listModels(activeProviderId, {
        baseUrl: apiBaseUrl,
      });
      setModels(loaded);
    } catch (caught: unknown) {
      setModelsError(errorMessage(caught, "Could not load models."));
    } finally {
      setModelsLoading(false);
    }
  }

  async function refreshEligibleDefaults(
    providerId: SystemAiProviderId,
  ): Promise<void> {
    await Promise.all([
      listEligibleModels(providerId, "chat", { baseUrl: apiBaseUrl }),
      listEligibleModels(providerId, "embedding", { baseUrl: apiBaseUrl }),
    ]);
  }

  async function onToggleModelEnabled(model: ProviderModel): Promise<void> {
    if (!activeProviderId || togglingModelId) {
      return;
    }
    const nextEnabled = !model.enabled;
    setTogglingModelId(model.model_id);
    setModelsError(null);
    try {
      const updated = await setModelEnabled(
        csrfToken,
        activeProviderId,
        model.model_id,
        nextEnabled,
        { baseUrl: apiBaseUrl },
      );
      setModels((current) =>
        current.map((item) =>
          item.model_id === updated.model_id ? updated : item,
        ),
      );
      const cards = await listProviders({ baseUrl: apiBaseUrl });
      const nextCard = cards.find((card) => card.provider === activeProviderId);
      if (nextCard) {
        setConnectedCard(nextCard);
        await onConnected(nextCard);
      }
      await refreshEligibleDefaults(activeProviderId);
    } catch (caught: unknown) {
      const message = errorMessage(
        caught,
        nextEnabled
          ? "Could not allow this model."
          : "Could not disable this model.",
      );
      // Keep the actionable error in the Models tab (not the parent page alert)
      // so the administrator sees it next to the switch that failed.
      setModelsError(message);
    } finally {
      setTogglingModelId(null);
    }
  }

  async function onRefreshModels(): Promise<void> {
    if (!activeProviderId || activeProviderId !== "openrouter") {
      return;
    }
    setRefreshingModels(true);
    setRefreshStatus(null);
    setModelsError(null);
    try {
      const card = await refreshModels(csrfToken, activeProviderId, {
        baseUrl: apiBaseUrl,
      });
      setConnectedCard(card);
      await onConnected(card);
      await reloadModelsList();
      if (catalogRefreshNeedsAttention(card)) {
        setRefreshStatus(
          "Catalog refresh did not complete. Last-known-good capabilities were kept.",
        );
      }
    } catch (caught: unknown) {
      setModelsError(
        errorMessage(caught, "Could not refresh the model catalog."),
      );
    } finally {
      setRefreshingModels(false);
    }
  }

  async function onConnect(event: SubmitEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const normalizedUrl = baseUrl.trim();
    if (!normalizedUrl) {
      setConnectionError("Base URL is required.");
      return;
    }
    setConnecting(true);
    setConnectionError(null);
    const key = apiKey.trim() || null;
    try {
      const card =
        mode === "edit" && provider
          ? await updateConnection(
              csrfToken,
              provider.provider,
              { base_url: normalizedUrl, api_key: key },
              { baseUrl: apiBaseUrl },
            )
          : connectedCard
            ? await updateConnection(
                csrfToken,
                connectedCard.provider,
                { base_url: normalizedUrl, api_key: key },
                { baseUrl: apiBaseUrl },
              )
            : await connectProvider(
                csrfToken,
                { base_url: normalizedUrl, api_key: key },
                { baseUrl: apiBaseUrl },
              );
      setApiKey("");
      setReplacingApiKey(false);
      setPendingApiKeyConfirmed(false);
      setDisplayName(card.display_name);
      setBaseUrl(card.base_url ?? normalizedUrl);
      setConnectedCard(card);
      await onConnected(card);
      try {
        const loaded = await listModels(card.provider, {
          baseUrl: apiBaseUrl,
        });
        setModels(loaded);
        setModelsError(null);
      } catch (caught: unknown) {
        setModels([]);
        setModelsError(errorMessage(caught, "Could not load models."));
      }
      setTab("models");
      window.requestAnimationFrame(() => {
        modelsTabRef.current?.focus();
      });
    } catch (caught: unknown) {
      // Keep connection failures in the dialog only — do not mirror onto the
      // page-level providers alert (avoids the same message twice).
      setConnectionError(
        errorMessage(caught, "Could not connect AI service."),
      );
    } finally {
      setConnecting(false);
    }
  }

  function onTabKeyDown(event: ReactKeyboardEvent<HTMLDivElement>): void {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
      return;
    }
    event.preventDefault();
    if (!modelsEnabled) {
      setTab("connection");
      return;
    }
    setTab((current) => {
      const next = current === "connection" ? "models" : "connection";
      window.requestAnimationFrame(() => {
        if (next === "models") {
          modelsTabRef.current?.focus();
        } else {
          initialRef.current?.focus();
        }
      });
      return next;
    });
  }

  function closeDialog(): void {
    setApiKey("");
    onDismiss();
  }

  const filteredModels = models.filter((model) => {
    if (modelFilter === "chat" && !model.supports_chat) {
      return false;
    }
    if (modelFilter === "embedding" && !model.supports_embedding) {
      return false;
    }
    if (modelFilter === "allowed" && !model.enabled) {
      return false;
    }
    const q = modelQuery.trim().toLowerCase();
    if (!q) {
      return true;
    }
    return (
      model.display_name.toLowerCase().includes(q) ||
      model.model_id.toLowerCase().includes(q)
    );
  });

  return (
    <DialogFrame
      open={open}
      titleId={titleId}
      descriptionId={descriptionId}
      initialFocusRef={initialRef}
      restoreFocusRef={restoreFocusRef}
      onDismiss={closeDialog}
      dismissDisabled={dialogBusy}
      panelClassName={AI_CONNECTION_PANEL_CLASS}
    >
      <div
        className="kern-ai-connection"
        aria-busy={dialogBusy || undefined}
      >
        {dialogBusy ? (
          <div className="kern-ai-connection__busy-overlay">
            <Loader label={dialogBusyLabel} size="sm" />
          </div>
        ) : null}
        <header className="kern-ai-connection__header">
          <div>
            <h2 id={titleId} className="kern-dialog-title">
              {mode === "add" ? "Add AI connection" : "Edit connection"}
            </h2>
            <p id={descriptionId} className="kern-dialog-body">
              Connection details and discovered models. Chat and Embedding
              selection stay under AI Defaults.
            </p>
          </div>
          <button
            type="button"
            className="kern-ai-connection__close"
            aria-label="Close"
            disabled={dialogBusy}
            onClick={closeDialog}
          >
            ×
          </button>
        </header>

        <div
          className="kern-ai-connection__tabs"
          role="tablist"
          aria-label="AI connection sections"
          onKeyDown={onTabKeyDown}
        >
          <button
            type="button"
            className="kern-hub-tab"
            role="tab"
            id={connectionTabId}
            aria-selected={tab === "connection"}
            aria-controls={connectionPanelId}
            tabIndex={tab === "connection" ? 0 : -1}
            onClick={() => setTab("connection")}
          >
            Connection
          </button>
          <button
            ref={modelsTabRef}
            type="button"
            className="kern-hub-tab"
            role="tab"
            id={modelsTabId}
            aria-selected={tab === "models"}
            aria-controls={modelsPanelId}
            aria-disabled={!modelsEnabled}
            disabled={!modelsEnabled}
            title={
              modelsEnabled ? undefined : "Connect first to load available models."
            }
            tabIndex={tab === "models" && modelsEnabled ? 0 : -1}
            onClick={() => {
              if (modelsEnabled) {
                setTab("models");
              }
            }}
          >
            Models
          </button>
        </div>

        <div className="kern-ai-connection__body">
          <div
            id={connectionPanelId}
            role="tabpanel"
            aria-labelledby={connectionTabId}
            hidden={tab !== "connection"}
            className="kern-ai-connection__panel kern-ai-connection__panel--connection"
          >
            <form
              className="kern-settings-stack kern-ai-connection__form"
              onSubmit={(event) => {
                void onConnect(event);
              }}
            >
              {!modelsEnabled ? (
                <p className="kern-settings-hint" role="note">
                  Connect first to load available models.
                </p>
              ) : null}
              <div className="kern-settings-field">
                <label htmlFor="ai-connection-display-name">Display name</label>
                <input
                  id="ai-connection-display-name"
                  className="kern-settings-input"
                  value={displayName}
                  readOnly={Boolean(connectedCard) || mode === "edit"}
                  placeholder="Detected after connect"
                  onChange={(event) => setDisplayName(event.target.value)}
                />
              </div>
              <div className="kern-settings-field">
                <label htmlFor="ai-connection-url">Base URL</label>
                <input
                  ref={initialRef}
                  id="ai-connection-url"
                  className="kern-settings-input"
                  type="url"
                  value={baseUrl}
                  required
                  onChange={(event) => setBaseUrl(event.target.value)}
                />
              </div>
              <div className="kern-settings-field">
                <span id="ai-connection-api-key-label">API key</span>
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
                        disabled={connecting}
                        onClick={() => {
                          setReplacingApiKey(true);
                          setPendingApiKeyConfirmed(false);
                          setApiKey("");
                          setConnectionError(null);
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
                      id="ai-connection-api-key-hint"
                      className="kern-settings-hint"
                    >
                      {apiKey.trim()
                        ? "New key ready. Applied when you click Connect."
                        : "Stored write-only. Never shown in full."}
                    </p>
                  </>
                ) : !hasStoredApiKey && pendingApiKeyConfirmed && apiKey.trim() ? (
                  <>
                    <div className="kern-credential-mask-field">
                      <input
                        id="ai-connection-api-key"
                        className="kern-settings-input kern-credential-mask-input"
                        type="password"
                        autoComplete="off"
                        value={apiKey}
                        readOnly
                        aria-labelledby="ai-connection-api-key-label"
                        aria-describedby="ai-connection-api-key-hint"
                      />
                      <button
                        type="button"
                        className="kern-credential-mask__action"
                        aria-label="Replace API key"
                        disabled={connecting}
                        onClick={() => {
                          setPendingApiKeyConfirmed(false);
                          setConnectionError(null);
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
                      id="ai-connection-api-key-hint"
                      className="kern-settings-hint"
                    >
                      New key ready. Applied when you click Connect.
                    </p>
                  </>
                ) : (
                  <>
                    <div className="kern-credential-mask-field">
                      <input
                        id="ai-connection-api-key"
                        className="kern-settings-input kern-credential-mask-input"
                        type="password"
                        autoComplete="off"
                        value={apiKey}
                        aria-labelledby="ai-connection-api-key-label"
                        aria-describedby="ai-connection-api-key-hint"
                        onChange={(event) => {
                          setApiKey(event.target.value);
                          setPendingApiKeyConfirmed(false);
                        }}
                      />
                      {hasStoredApiKey || apiKey.trim() ? (
                        <div className="kern-credential-mask__actions">
                          <button
                            type="button"
                            className="kern-credential-mask__action"
                            aria-label="Confirm new API key"
                            disabled={connecting || !apiKey.trim()}
                            onClick={() => {
                              if (hasStoredApiKey) {
                                setReplacingApiKey(false);
                              } else {
                                setPendingApiKeyConfirmed(true);
                              }
                              setConnectionError(null);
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
                            disabled={connecting}
                            onClick={() => {
                              setReplacingApiKey(false);
                              setPendingApiKeyConfirmed(false);
                              setApiKey("");
                              setConnectionError(null);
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
                      id="ai-connection-api-key-hint"
                      className="kern-settings-hint"
                    >
                      {hasStoredApiKey
                        ? "Paste the new key, then confirm with the save icon. Applied when you click Connect."
                        : "Optional. Required when the detected service needs credentials."}
                    </p>
                  </>
                )}
              </div>
              {connectionError ? (
                <div className="kern-settings-callout kern-settings-callout--error">
                  <div role="alert">{connectionError}</div>
                </div>
              ) : null}
              <div className="kern-ai-connection__inline-actions">
                <Button
                  type="submit"
                  disabled={connecting || refreshingModels}
                >
                  Connect
                </Button>
              </div>
            </form>
          </div>

          <div
            id={modelsPanelId}
            role="tabpanel"
            aria-labelledby={modelsTabId}
            hidden={tab !== "models"}
            className="kern-ai-connection__panel"
          >
            {modelsEnabled ? (
              <div className="kern-ai-connection__models">
                <div className="kern-ai-connection__models-toolbar">
                  <div className="kern-settings-field">
                    <label htmlFor="ai-connection-model-search">
                      Search models
                    </label>
                    <input
                      id="ai-connection-model-search"
                      className="kern-settings-input"
                      type="search"
                      value={modelQuery}
                      onChange={(event) => setModelQuery(event.target.value)}
                      placeholder="Search by name or model ID"
                      autoComplete="off"
                      aria-controls={
                        filteredModels.length > 0
                          ? "ai-connection-model-list"
                          : undefined
                      }
                    />
                  </div>
                  <div className="kern-settings-field">
                    <span id="ai-connection-model-filter-label">
                      Filter models
                    </span>
                    <div
                      className="kern-hub-tabs kern-ai-connection__model-filters"
                      role="group"
                      aria-labelledby="ai-connection-model-filter-label"
                    >
                      {MODEL_FILTER_OPTIONS.map((option) => (
                        <button
                          key={option.value}
                          type="button"
                          className="kern-hub-tab"
                          aria-pressed={modelFilter === option.value}
                          onClick={() => setModelFilter(option.value)}
                        >
                          {option.label}
                        </button>
                      ))}
                    </div>
                  </div>
                  {supportsCatalogRefresh ? (
                    <div className="kern-ai-connection__models-refresh">
                      <div className="kern-ai-connection__models-refresh-row">
                        {connectedCard?.catalog_refresh_health ? (
                          <span
                            className={catalogHealthClassName(
                              connectedCard.catalog_refresh_health,
                            )}
                            role="status"
                          >
                            Catalog: {connectedCard.catalog_refresh_health}
                            {lastSuccessfulRefresh
                              ? ` · Last updated ${lastSuccessfulRefresh}`
                              : null}
                          </span>
                        ) : (
                          <span aria-hidden="true" />
                        )}
                        <Button
                          type="button"
                          variant="ghost"
                          className="kern-ai-connection__refresh-btn"
                          aria-label="Refresh models"
                          title="Refresh models"
                          aria-busy={refreshingModels || undefined}
                          disabled={
                            connecting ||
                            refreshingModels ||
                            modelsLoading ||
                            togglingModelId !== null
                          }
                          onClick={() => {
                            void onRefreshModels();
                          }}
                        >
                          <svg
                            className="kern-ai-connection__refresh-icon"
                            viewBox="0 0 24 24"
                            width="32"
                            height="32"
                            aria-hidden="true"
                            focusable="false"
                            shapeRendering="geometricPrecision"
                          >
                            <defs>
                              <linearGradient
                                id={`${refreshIconId}-fill`}
                                x1="0%"
                                y1="0%"
                                x2="100%"
                                y2="100%"
                              >
                                <stop
                                  offset="0%"
                                  stopColor="var(--kern-control-highlight)"
                                />
                                <stop
                                  offset="42%"
                                  stopColor="var(--kern-accent)"
                                />
                                <stop
                                  offset="100%"
                                  stopColor="var(--kern-accent)"
                                />
                              </linearGradient>
                            </defs>
                            <g
                              className="kern-ai-connection__refresh-icon-depth"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="3.25"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            >
                              <path d="M20.4 10.6A8 8 0 0 0 6.9 6.4L4.6 8.4" />
                              <path d="M20.4 3.2v5.6h-5.6" />
                              <path d="M3.6 13.4a8 8 0 0 0 13.5 4.2l2.3-2" />
                              <path d="M3.6 20.8v-5.6h5.6" />
                            </g>
                            <g
                              fill="none"
                              stroke={`url(#${refreshIconId}-fill)`}
                              strokeWidth="3.25"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            >
                              <path d="M20.4 10.6A8 8 0 0 0 6.9 6.4L4.6 8.4" />
                              <path d="M20.4 3.2v5.6h-5.6" />
                              <path d="M3.6 13.4a8 8 0 0 0 13.5 4.2l2.3-2" />
                              <path d="M3.6 20.8v-5.6h5.6" />
                            </g>
                          </svg>
                        </Button>
                      </div>
                      {refreshStatus ? (
                        <p className="kern-settings-hint" role="status">
                          {refreshStatus}
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                </div>
                {!dialogBusy && modelsError ? (
                  <div className="kern-settings-callout kern-settings-callout--error">
                    <div role="alert">{modelsError}</div>
                  </div>
                ) : null}
                {!dialogBusy && !modelsError && filteredModels.length === 0 ? (
                  <p className="kern-settings-hint" role="status">
                    {models.length === 0
                      ? "No models discovered yet."
                      : "No models match this filter."}
                  </p>
                ) : null}
                {!dialogBusy && filteredModels.length > 0 ? (
                  <ul
                    id="ai-connection-model-list"
                    className="kern-ai-connection__model-list"
                  >
                    {filteredModels.map((model) => (
                      <li
                        key={model.model_id}
                        className="kern-ai-connection__model-row"
                      >
                        <div className="kern-ai-connection__model-row-main">
                          <strong>{model.display_name}</strong>
                          <p className="kern-settings-hint">
                            Model ID: <code>{model.model_id}</code>
                          </p>
                          <p className="kern-settings-hint">
                            {model.capability_status === "verified" ? (
                              <span className="kern-badge">Verified</span>
                            ) : (
                              <span className="kern-badge">Unverified</span>
                            )}
                            {model.supports_chat ? (
                              <span className="kern-badge">Chat</span>
                            ) : null}
                            {model.supports_embedding ? (
                              <span className="kern-badge">Embedding</span>
                            ) : null}
                            {model.availability === "unavailable" ? (
                              <span className="kern-badge">Unavailable</span>
                            ) : null}
                          </p>
                        </div>
                        <button
                          type="button"
                          className={[
                            "kern-switch",
                            model.enabled ? "is-on" : "",
                          ]
                            .filter(Boolean)
                            .join(" ")}
                          role="switch"
                          aria-checked={model.enabled}
                          aria-label={
                            model.enabled
                              ? `Disable ${model.display_name}`
                              : `Allow ${model.display_name}`
                          }
                          disabled={
                            togglingModelId === model.model_id ||
                            connecting ||
                            refreshingModels
                          }
                          onClick={() => {
                            void onToggleModelEnabled(model);
                          }}
                        >
                          <span
                            className="kern-switch-track"
                            aria-hidden="true"
                          >
                            <span className="kern-switch-thumb" />
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </DialogFrame>
  );
}
