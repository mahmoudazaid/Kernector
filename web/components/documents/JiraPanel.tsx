"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import {
  JiraConnectWizard,
  type JiraEdition,
  type JiraWizardStep,
} from "@/components/documents/JiraConnectWizard";
import { JiraPicker } from "@/components/documents/JiraPicker";
import { Loader } from "@/components/ui/Loader";
import {
  disconnectJira,
  getJiraConfiguration,
  getJiraStatus,
  jiraOAuthStartUrl,
  listJiraProjects,
  listJiraSites,
  putJiraConfiguration,
  putJiraSelection,
  putJiraSite,
  submitJiraPat,
  syncJira,
  type DisconnectJiraOptions,
  type GetJiraConfigurationOptions,
  type GetJiraStatusOptions,
  type JiraConfigurationResponse,
  type JiraProjectPageResponse,
  type JiraSelectionResponse,
  type JiraSiteListResponse,
  type JiraStatusResponse,
  type ListJiraProjectsOptions,
  type ListJiraSitesOptions,
  type PutJiraConfigurationOptions,
  type PutJiraSelectionOptions,
  type PutJiraSiteOptions,
  type SubmitJiraPatOptions,
  type SyncJiraOptions,
} from "@/lib/api/connectors";
import { ApiError, isAbortError } from "@/lib/api/errors";
import { formatTimestamp } from "@/lib/format/timestamp";
import { consumeJiraCallback } from "@/lib/documents/jira-callback";

export type JiraPanelProps = {
  apiBaseUrl: string;
  oauthCallback?: string | null;
  /** Workspace ``workspace.connectors.manage``; false ⇒ read-only config. */
  canManageConnectors?: boolean;
  getStatus?: (options: GetJiraStatusOptions) => Promise<JiraStatusResponse>;
  getConfiguration?: (
    options: GetJiraConfigurationOptions,
  ) => Promise<JiraConfigurationResponse>;
  putConfiguration?: (
    options: PutJiraConfigurationOptions,
  ) => Promise<JiraConfigurationResponse>;
  listSites?: (options: ListJiraSitesOptions) => Promise<JiraSiteListResponse>;
  selectSite?: (options: PutJiraSiteOptions) => Promise<JiraSelectionResponse>;
  listProjects?: (
    options: ListJiraProjectsOptions,
  ) => Promise<JiraProjectPageResponse>;
  saveSelection?: (
    options: PutJiraSelectionOptions,
  ) => Promise<JiraSelectionResponse>;
  syncNow?: (options: SyncJiraOptions) => Promise<unknown>;
  disconnect?: (options: DisconnectJiraOptions) => Promise<void>;
  submitPat?: (options: SubmitJiraPatOptions) => Promise<JiraStatusResponse>;
  onConnectionChange?: (connected: boolean) => void;
  onCatalogChange?: () => void;
  reloadToken?: number;
  onOAuthCallbackConsumed?: () => void;
};

type StatusView =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; status: JiraStatusResponse };

const NO_KEYS: string[] = [];

const ABORT_COPY =
  "The sync request was cancelled or timed out. The run may still be in progress on the server.";

const CALLBACK_ERRORS: Record<string, string> = {
  denied: "Jira authorization was cancelled. You can try connecting again.",
  error: "Jira authorization failed. Start Connect again.",
  invalid_state:
    "This Jira authorization link is no longer valid. Start Connect again.",
  unconfigured: "Jira OAuth is not configured on the server.",
  no_site:
    "This Atlassian account has no Jira Cloud site this app can read. Check site access, then connect again.",
};

const DC_REJECTED_COPY =
  "Jira Data Center rejected the workspace credential. Reconnect with OAuth or a Personal Access Token.";
const GRANDFATHER_HTTP_COPY =
  "This workspace uses an HTTP base URL that is grandfathered until Story D. Prefer HTTPS for new configuration.";
const NOT_CONFIGURED_HINT =
  "Choose a Jira edition for this workspace before connecting.";
const NOT_CONFIGURED_MEMBER_HINT =
  "Ask a workspace admin to configure Jira before connecting.";
const AVAILABLE_HINT = "Sync issues from Jira Cloud or Data Center";

const EMPTY_CONFIG: JiraConfigurationResponse = {
  edition: null,
  base_url: null,
  version: 0,
  url_provenance: null,
  http_grandfather_warning: false,
};

function actionErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.detail;
  }
  return "The request failed. Please try again later.";
}

function statusHasGrandfatherWarning(status: JiraStatusResponse | null): boolean {
  return Boolean(status?.http_grandfather_warning);
}

function statusIsNotConfigured(status: JiraStatusResponse | null): boolean {
  return status?.connection_state === "not_configured";
}

function asEdition(
  value: JiraConfigurationResponse["edition"] | JiraStatusResponse["mode"],
): JiraEdition | null {
  return value === "cloud" || value === "data_center" ? value : null;
}

function purgeProjectsDescription(dropped: string[]): string {
  const noun = dropped.length === 1 ? "project" : "projects";
  const determiner = dropped.length === 1 ? "its" : "their";
  return `Removing ${noun} ${dropped.join(", ")} will delete ${determiner} synced issues from the knowledge base. This cannot be undone from here.`;
}

export function JiraIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path
        d="M10 2.5 17.5 10 10 17.5 2.5 10 10 2.5Zm0 4.2L6.7 10l3.3 3.3 3.3-3.3L10 6.7Z"
        fill="currentColor"
      />
    </svg>
  );
}

export function JiraPanel({
  apiBaseUrl,
  canManageConnectors = false,
  getStatus = getJiraStatus,
  getConfiguration = getJiraConfiguration,
  putConfiguration = putJiraConfiguration,
  listSites = listJiraSites,
  selectSite = putJiraSite,
  listProjects = listJiraProjects,
  saveSelection = putJiraSelection,
  syncNow = syncJira,
  disconnect = disconnectJira,
  submitPat = submitJiraPat,
  onConnectionChange,
  onCatalogChange,
  reloadToken = 0,
  oauthCallback = null,
  onOAuthCallbackConsumed,
}: JiraPanelProps) {
  const [view, setView] = useState<StatusView>({ kind: "loading" });
  const [configuration, setConfiguration] =
    useState<JiraConfigurationResponse | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardInitialStep, setWizardInitialStep] = useState<
    JiraWizardStep | undefined
  >(undefined);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerNotice, setPickerNotice] = useState<string | null>(null);
  const [disconnectOpen, setDisconnectOpen] = useState(false);
  const [pendingKeys, setPendingKeys] = useState<string[] | null>(null);
  const [pendingDrops, setPendingDrops] = useState<string[]>([]);
  const [pendingSite, setPendingSite] = useState<string | null>(null);
  const [patValue, setPatValue] = useState("");
  const busyRef = useRef(false);
  const onConnectionChangeRef = useRef(onConnectionChange);
  const onCatalogChangeRef = useRef(onCatalogChange);
  const onOAuthCallbackConsumedRef = useRef(onOAuthCallbackConsumed);

  useEffect(() => {
    onConnectionChangeRef.current = onConnectionChange;
    onCatalogChangeRef.current = onCatalogChange;
    onOAuthCallbackConsumedRef.current = onOAuthCallbackConsumed;
  });

  useEffect(() => {
    return () => {
      setPatValue("");
    };
  }, []);

  function applyConfiguration(next: JiraConfigurationResponse) {
    setConfiguration(next);
  }

  async function loadConfiguration(): Promise<JiraConfigurationResponse> {
    try {
      const next = await getConfiguration({ baseUrl: apiBaseUrl });
      applyConfiguration(next);
      return next;
    } catch {
      applyConfiguration(EMPTY_CONFIG);
      return EMPTY_CONFIG;
    }
  }

  async function loadStatus(): Promise<JiraStatusResponse | null> {
    try {
      const [status] = await Promise.all([
        getStatus({ baseUrl: apiBaseUrl }),
        loadConfiguration(),
      ]);
      setView({ kind: "ready", status });
      return status;
    } catch (error) {
      setView({ kind: "error", message: actionErrorMessage(error) });
      return null;
    }
  }

  useEffect(() => {
    void loadStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mount once
  }, []);

  useEffect(() => {
    if (oauthCallback == null) {
      return;
    }
    const jira = oauthCallback;
    consumeJiraCallback();
    onOAuthCallbackConsumedRef.current?.();
    if (jira === "connected") {
      setWizardInitialStep("projects");
      setWizardOpen(true);
      void loadStatus();
    } else {
      setActionError(CALLBACK_ERRORS[jira] ?? CALLBACK_ERRORS.error);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- callback token
  }, [oauthCallback]);

  useEffect(() => {
    if (reloadToken === 0) {
      return;
    }
    void loadStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- parent nonce
  }, [reloadToken]);

  const status = view.kind === "ready" ? view.status : null;
  const dataCenter = status?.mode === "data_center";
  const connected = Boolean(status?.connected);
  const documentCount = status?.document_count ?? 0;
  const currentKeys = status?.project_keys ?? NO_KEYS;
  const notConfigured = statusIsNotConfigured(status);
  const showGrandfatherWarning =
    statusHasGrandfatherWarning(status) ||
    Boolean(configuration?.http_grandfather_warning);
  const savedEdition =
    asEdition(configuration?.edition) ?? asEdition(status?.mode);
  const editionBadge =
    savedEdition === "data_center"
      ? "Data Center"
      : savedEdition === "cloud"
        ? "Cloud"
        : null;

  useEffect(() => {
    if (view.kind === "loading") {
      return;
    }
    onConnectionChangeRef.current?.(connected);
  }, [connected, view.kind]);

  async function runBusy(action: () => Promise<void>) {
    if (busyRef.current) {
      return;
    }
    busyRef.current = true;
    setBusy(true);
    setActionError(null);
    try {
      await action();
    } catch (error) {
      if (isAbortError(error)) {
        setActionError(ABORT_COPY);
        void loadStatus();
        onCatalogChangeRef.current?.();
      } else {
        setActionError(actionErrorMessage(error));
      }
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  function onSync() {
    if (status?.setup_required || currentKeys.length === 0) {
      setPickerOpen(true);
      return;
    }
    void runBusy(async () => {
      await syncNow({ baseUrl: apiBaseUrl });
      await loadStatus();
      onCatalogChangeRef.current?.();
    });
  }

  function saveProjects(keys: string[]) {
    setPendingKeys(null);
    setPendingDrops([]);
    setPickerOpen(false);
    void runBusy(async () => {
      await saveSelection({ baseUrl: apiBaseUrl, projectKeys: keys });
      if (keys.length > 0) {
        await syncNow({ baseUrl: apiBaseUrl });
      }
      await loadStatus();
      onCatalogChangeRef.current?.();
    });
  }

  function onPickerConfirm(keys: string[]) {
    const next = new Set(keys);
    const dropped = currentKeys.filter((key) => !next.has(key));
    if (dropped.length > 0 && documentCount > 0) {
      setPendingKeys(keys);
      setPendingDrops(dropped);
      return;
    }
    saveProjects(keys);
  }

  function saveSite(cloudId: string) {
    setPendingSite(null);
    setPickerNotice(null);
    void runBusy(async () => {
      try {
        await selectSite({ baseUrl: apiBaseUrl, cloudId });
      } catch (error) {
        setPickerNotice(actionErrorMessage(error));
        return;
      }
      await loadStatus();
      onCatalogChangeRef.current?.();
    });
  }

  function onSelectSite(cloudId: string) {
    const current = status?.site?.cloud_id ?? null;
    if (current && current !== cloudId && documentCount > 0) {
      setPendingSite(cloudId);
      return;
    }
    saveSite(cloudId);
  }

  function onDisconnect() {
    void runBusy(async () => {
      await disconnect({ baseUrl: apiBaseUrl });
      setDisconnectOpen(false);
      setPickerOpen(false);
      setWizardOpen(false);
      await loadStatus();
      onCatalogChangeRef.current?.();
    });
  }

  const reauth = Boolean(status?.reauthorization_required);
  const siteRequired = status?.connection_state === "site_selection_required";
  const setupRequired = Boolean(status?.setup_required);
  const oauthReady = Boolean(status?.oauth_ready);
  const patConnectAvailable = Boolean(status?.pat_connect_available);
  const statusLabel =
    view.kind === "loading"
      ? "Checking"
      : view.kind === "error"
        ? "Unavailable"
        : reauth
          ? "Reconnect required"
          : siteRequired
            ? "Choose a site"
            : setupRequired
              ? "Choose projects"
              : connected
                ? "Connected"
                : "Available";
  const statusPillClass =
    reauth || view.kind === "error"
      ? "kern-source-status is-muted"
      : siteRequired || setupRequired
        ? "kern-source-status is-setup"
        : "kern-source-status";
  const kindLine = editionBadge
    ? `${editionBadge} · Project issues`
    : "Project issues";

  const lastSync = status?.last_sync ?? null;
  const failedCount = lastSync?.failed_count ?? 0;
  const alertMessage =
    view.kind === "error"
      ? view.message
      : (actionError ??
        (reauth
          ? dataCenter
            ? DC_REJECTED_COPY
            : "Jira authorization was revoked. Connect again."
          : null));

  function onReconnectOAuth() {
    if (status !== null && !status.oauth_ready) {
      setActionError(CALLBACK_ERRORS.unconfigured);
      return;
    }
    setRedirecting(true);
    window.location.assign(jiraOAuthStartUrl(apiBaseUrl));
  }

  function onSubmitPat() {
    const token = patValue;
    void runBusy(async () => {
      try {
        const next = await submitPat({ baseUrl: apiBaseUrl, pat: token });
        setView({ kind: "ready", status: next });
      } finally {
        setPatValue("");
      }
    });
  }

  function openWizard(step?: JiraWizardStep) {
    setActionError(null);
    setWizardInitialStep(step);
    setWizardOpen(true);
  }

  function closeWizard() {
    setWizardOpen(false);
    setWizardInitialStep(undefined);
  }

  const canOpenConnect =
    view.kind !== "loading" &&
    (canManageConnectors || !notConfigured);

  const reconnectControl = oauthReady ? (
    <Button type="button" disabled={busy || redirecting} onClick={onReconnectOAuth}>
      {redirecting
        ? dataCenter
          ? "Redirecting…"
          : "Redirecting to Atlassian…"
        : "Reconnect"}
    </Button>
  ) : null;

  const patForm = patConnectAvailable ? (
    <form
      className="kern-jira-pat-form"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmitPat();
      }}
    >
      <label className="kern-settings-field">
        <span className="visually-hidden">Personal Access Token</span>
        <input
          className="kern-settings-input"
          type="password"
          name="jira-dc-pat"
          autoComplete="off"
          value={patValue}
          disabled={busy}
          placeholder="Personal Access Token"
          onChange={(event) => setPatValue(event.target.value)}
        />
      </label>
      <Button
        type="submit"
        disabled={busy || patValue.trim().length === 0}
        aria-label={
          reauth
            ? "Reconnect with Personal Access Token"
            : "Connect with Personal Access Token"
        }
      >
        Reconnect
      </Button>
    </form>
  ) : null;

  const wizard = (
    <JiraConnectWizard
      open={wizardOpen}
      apiBaseUrl={apiBaseUrl}
      savedEdition={savedEdition}
      canChangeEdition={canManageConnectors}
      configurationVersion={configuration?.version ?? 0}
      configurationBaseUrl={configuration?.base_url ?? null}
      oauthReady={oauthReady}
      patConnectAvailable={patConnectAvailable}
      notConfigured={notConfigured}
      site={status?.site ?? null}
      initialStep={wizardInitialStep}
      busy={busy}
      putConfiguration={putConfiguration}
      submitPat={submitPat}
      selectSite={selectSite}
      listSites={listSites}
      listProjects={listProjects}
      saveSelection={saveSelection}
      syncNow={syncNow}
      onConfigurationSaved={(next) => {
        applyConfiguration(next);
      }}
      onAuthenticated={(next) => {
        setView({ kind: "ready", status: next });
      }}
      onComplete={() => {
        closeWizard();
        void runBusy(async () => {
          await loadStatus();
          onCatalogChangeRef.current?.();
        });
      }}
      onDismiss={() => {
        closeWizard();
        void loadStatus();
      }}
    />
  );

  const availableCard = (
    <div className="kern-drive-available">
      {alertMessage ? (
        <div
          className="kern-settings-callout kern-settings-callout--error kern-drive-available-alert"
          role="alert"
        >
          <p>{alertMessage}</p>
        </div>
      ) : null}
      <article className="kern-available-card">
        <span className="kern-source-icon">
          <JiraIcon />
        </span>
        <div className="kern-available-copy">
          <h3>Jira</h3>
          <p className="kern-source-kind">
            {notConfigured
              ? canManageConnectors
                ? NOT_CONFIGURED_HINT
                : NOT_CONFIGURED_MEMBER_HINT
              : AVAILABLE_HINT}
          </p>
        </div>
        {view.kind === "loading" ? (
          <p className="visually-hidden" role="status">
            Loading Jira…
          </p>
        ) : null}
        {canOpenConnect ? (
          <Button
            type="button"
            disabled={view.kind === "loading"}
            onClick={() => openWizard()}
          >
            Connect
          </Button>
        ) : null}
      </article>
    </div>
  );

  const cardBusy = busy && !pickerOpen && !wizardOpen;
  const pendingSiteName = status?.site?.name ?? "the current site";

  const connectedCard = (
    <article className="kern-source-card" aria-busy={cardBusy}>
      {cardBusy ? (
        <div className="kern-source-busy-overlay">
          <Loader label="Syncing Jira" size="sm" />
        </div>
      ) : null}
      <div className="kern-source-card-title">
        <div className="kern-source-name">
          <span className="kern-source-icon">
            <JiraIcon />
          </span>
          <div>
            <h3>Jira</h3>
            <p className="kern-source-kind">{kindLine}</p>
          </div>
        </div>
        <span className={statusPillClass}>{statusLabel}</span>
      </div>

      {alertMessage ? (
        <div
          className="kern-settings-callout kern-settings-callout--error"
          role="alert"
        >
          <p>{alertMessage}</p>
        </div>
      ) : null}

      {showGrandfatherWarning ? (
        <div
          className="kern-settings-callout kern-settings-callout--warn"
          role="status"
        >
          <p>{GRANDFATHER_HTTP_COPY}</p>
        </div>
      ) : null}

      {setupRequired && !reauth ? (
        <div
          className="kern-settings-callout kern-settings-callout--warn"
          role="status"
        >
          <p>
            {siteRequired
              ? "Choose a Jira site, then pick projects to sync."
              : "Choose Jira projects to sync before indexing."}
          </p>
        </div>
      ) : null}

      <div className="kern-source-metrics">
        <div>
          <span className="kern-metric-label">Account</span>
          <span className="kern-metric-value">
            {status?.account_name ?? "Connected account"}
          </span>
        </div>
        <div>
          <span className="kern-metric-label">Indexed</span>
          <span className="kern-metric-value">{documentCount}</span>
        </div>
      </div>

      <div className="kern-sync-section" role="status">
        <div className="kern-sync-heading">
          <h3>{dataCenter ? "Server" : "Site"}</h3>
          <span className="kern-sync-time">
            {status?.site?.name ??
              configuration?.base_url ??
              (dataCenter ? "Not verified" : "Not selected")}
          </span>
        </div>
        <div className="kern-sync-heading">
          <h3>Projects</h3>
          <span className="kern-sync-time">
            {currentKeys.length > 0 ? currentKeys.join(", ") : "Not selected"}
          </span>
        </div>
        <div className="kern-sync-heading">
          <h3>Last synced</h3>
          <time className="kern-sync-time" dateTime={lastSync?.synced_at}>
            {lastSync ? formatTimestamp(lastSync.synced_at) : "Never"}
          </time>
        </div>
      </div>

      {failedCount > 0 ? (
        <div className="kern-settings-callout kern-settings-callout--warn">
          <p>
            {failedCount === 1
              ? "1 issue failed to index. See Documents."
              : `${failedCount} issues failed to index. See Documents.`}
          </p>
        </div>
      ) : null}

      <div className="kern-source-actions is-split">
        <div className="kern-action-group">
          {reauth ? (
            <>
              {reconnectControl}
              {patForm}
            </>
          ) : (
            <>
              <Button
                type="button"
                disabled={busy}
                onClick={() => setPickerOpen(true)}
              >
                Browse
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={busy}
                onClick={onSync}
              >
                Sync
              </Button>
            </>
          )}
        </div>
        <Button
          type="button"
          variant="danger"
          disabled={busy}
          onClick={() => setDisconnectOpen(true)}
        >
          Disconnect
        </Button>
      </div>

      {pickerOpen && !reauth ? (
        <JiraPicker
          open
          apiBaseUrl={apiBaseUrl}
          site={status?.site ?? null}
          initialProjectKeys={currentKeys}
          busy={busy}
          dataCenter={dataCenter}
          listSites={listSites}
          listProjects={listProjects}
          notice={pickerNotice}
          onSelectSite={onSelectSite}
          onConfirm={onPickerConfirm}
          onCancel={() => {
            setPickerNotice(null);
            setPickerOpen(false);
          }}
        />
      ) : null}

      <ConfirmDialog
        open={pendingKeys !== null}
        title="Remove synced Jira documents?"
        description={purgeProjectsDescription(pendingDrops)}
        confirmLabel="Remove"
        cancelLabel="Cancel"
        tone="danger"
        busy={busy}
        onCancel={() => {
          setPendingKeys(null);
          setPendingDrops([]);
        }}
        onConfirm={() => {
          if (pendingKeys !== null) {
            saveProjects(pendingKeys);
          }
        }}
      />

      <ConfirmDialog
        open={pendingSite !== null}
        title="Switch Jira site?"
        description={`Switching away from ${pendingSiteName} clears the project selection and deletes its synced issues from the knowledge base.`}
        confirmLabel="Switch site"
        cancelLabel="Cancel"
        tone="danger"
        busy={busy}
        onCancel={() => setPendingSite(null)}
        onConfirm={() => {
          if (pendingSite !== null) {
            saveSite(pendingSite);
          }
        }}
      />

      <ConfirmDialog
        open={disconnectOpen}
        title={
          dataCenter
            ? "Disconnect Jira Data Center?"
            : "Disconnect Jira?"
        }
        description={
          dataCenter
            ? "This clears the workspace Hub credential and deletes synced Jira issues from this workspace. Revoke the token in Jira if it should no longer grant access."
            : "This removes the stored Jira grant and deletes synced Jira issues from this workspace. Atlassian has no revoke endpoint; remove the app under your Atlassian account's connected apps to revoke access there."
        }
        confirmLabel="Disconnect"
        cancelLabel="Cancel"
        tone="danger"
        busy={busy}
        onCancel={() => setDisconnectOpen(false)}
        onConfirm={onDisconnect}
      />
    </article>
  );

  return (
    <>
      {connected ? connectedCard : availableCard}
      {wizard}
    </>
  );
}
