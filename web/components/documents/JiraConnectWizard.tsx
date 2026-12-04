"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { DialogFrame } from "@/components/ui/DialogFrame";
import { Loader } from "@/components/ui/Loader";
import { ApiError, isAbortError } from "@/lib/api/errors";
import {
  jiraOAuthStartUrl,
  listJiraProjects,
  listJiraSites,
  type JiraConfigurationResponse,
  type JiraProjectItemResponse,
  type JiraProjectPageResponse,
  type JiraSiteListResponse,
  type JiraSiteResponse,
  type JiraStatusResponse,
  type ListJiraProjectsOptions,
  type ListJiraSitesOptions,
  type PutJiraConfigurationOptions,
  type PutJiraSelectionOptions,
  type PutJiraSiteOptions,
  type SubmitJiraPatOptions,
  type SyncJiraOptions,
} from "@/lib/api/connectors";

export type JiraEdition = "cloud" | "data_center";
export type JiraAuthMethod = "oauth" | "pat";
export type JiraWizardStep =
  | "edition"
  | "configure"
  | "projects"
  | "review";

export type JiraConnectWizardProps = {
  open: boolean;
  apiBaseUrl: string;
  /**
   * Previously saved workspace edition. Prefills the draft on open; Cancel /
   * Connect always start at Edition unless `initialStep` is set (e.g. OAuth return).
   */
  savedEdition: JiraEdition | null;
  /** Admins can go Back to change edition before auth completes. */
  canChangeEdition?: boolean;
  configurationVersion: number;
  configurationBaseUrl: string | null;
  /** Status flags after configuration exists; ignored while not_configured. */
  oauthReady: boolean;
  patConnectAvailable: boolean;
  notConfigured: boolean;
  /** Current site after auth (Cloud or DC server). */
  site: JiraSiteResponse | null;
  initialStep?: JiraWizardStep;
  busy?: boolean;
  putConfiguration: (
    options: PutJiraConfigurationOptions,
  ) => Promise<JiraConfigurationResponse>;
  submitPat: (options: SubmitJiraPatOptions) => Promise<JiraStatusResponse>;
  selectSite: (options: PutJiraSiteOptions) => Promise<unknown>;
  listSites?: (options: ListJiraSitesOptions) => Promise<JiraSiteListResponse>;
  listProjects?: (
    options: ListJiraProjectsOptions,
  ) => Promise<JiraProjectPageResponse>;
  saveSelection: (
    options: PutJiraSelectionOptions,
  ) => Promise<unknown>;
  syncNow: (options: SyncJiraOptions) => Promise<unknown>;
  onConfigurationSaved: (next: JiraConfigurationResponse) => void;
  onAuthenticated: (status: JiraStatusResponse) => void;
  onComplete: () => void;
  onDismiss: () => void;
};

type SitesView =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; sites: JiraSiteResponse[] };

type ProjectsView =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | {
      kind: "ready";
      projects: JiraProjectItemResponse[];
      nextStartAt: number | null;
    };

type ProjectSubstep = "site" | "projects";

function actionErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.detail;
  }
  if (isAbortError(error)) {
    return "The request was cancelled.";
  }
  return "The request failed. Please try again later.";
}

function CloseGlyph() {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path
        d="M5 5l10 10M15 5 5 15"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

function projectCountLabel(count: number): string {
  if (count === 1) {
    return "1 project selected";
  }
  return `${count} projects selected`;
}

function editionLabel(edition: JiraEdition | null): string {
  if (edition === "data_center") {
    return "Data Center";
  }
  if (edition === "cloud") {
    return "Cloud";
  }
  return "Not set";
}

function authMethodLabel(method: JiraAuthMethod): string {
  return method === "pat" ? "Personal Access Token" : "OAuth";
}

function resolveInitialStep(
  initialStep: JiraWizardStep | undefined,
): JiraWizardStep {
  return initialStep ?? "edition";
}

export function JiraConnectWizard({
  open,
  apiBaseUrl,
  savedEdition,
  canChangeEdition = true,
  configurationVersion,
  configurationBaseUrl,
  oauthReady,
  patConnectAvailable,
  notConfigured,
  site,
  initialStep,
  busy = false,
  putConfiguration,
  submitPat,
  selectSite,
  listSites = listJiraSites,
  listProjects = listJiraProjects,
  saveSelection,
  syncNow,
  onConfigurationSaved,
  onAuthenticated,
  onComplete,
  onDismiss,
}: JiraConnectWizardProps) {
  const titleId = useId();
  const descriptionId = useId();

  const [step, setStep] = useState<JiraWizardStep>(() =>
    resolveInitialStep(initialStep),
  );
  const [edition, setEdition] = useState<JiraEdition | null>(savedEdition);
  const [baseUrl, setBaseUrl] = useState(configurationBaseUrl ?? "");
  const [authMethod, setAuthMethod] = useState<JiraAuthMethod>("oauth");
  const [patValue, setPatValue] = useState("");
  const [localBusy, setLocalBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [redirecting, setRedirecting] = useState(false);

  const [projectSubstep, setProjectSubstep] = useState<ProjectSubstep>(
    site || edition === "data_center" ? "projects" : "site",
  );
  const [sitesView, setSitesView] = useState<SitesView>({ kind: "loading" });
  const [projectsView, setProjectsView] = useState<ProjectsView>({
    kind: "loading",
  });
  const [chosenSite, setChosenSite] = useState<string | null>(
    site?.cloud_id ?? null,
  );
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [siteName, setSiteName] = useState<string | null>(site?.name ?? null);

  const isBusy = busy || localBusy || redirecting;
  const dataCenter = edition === "data_center";
  // Cloud is always OAuth. DC OAuth only when the server wired Hub OAuth
  // (status.oauth_ready). Do not use notConfigured here — that flag is true
  // before any edition is saved and would offer Cloud 3LO on a DC path,
  // which redirects to jira=unconfigured (no jira_data_center.oauth).
  const showOauth =
    edition === "cloud" || (edition === "data_center" && oauthReady);
  const showPat =
    edition === "data_center" && (notConfigured || patConnectAvailable);

  const wasOpenRef = useRef(false);
  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      return;
    }
    // Initialize draft only when the dialog opens, not when parent props
    // refresh mid-flow (e.g. after putConfiguration).
    if (wasOpenRef.current) {
      return;
    }
    wasOpenRef.current = true;
    const nextEdition = savedEdition;
    setEdition(nextEdition);
    setBaseUrl(configurationBaseUrl ?? "");
    setAuthMethod(nextEdition === "data_center" ? "pat" : "oauth");
    setPatValue("");
    setError(null);
    setRedirecting(false);
    setLocalBusy(false);
    setSelectedKeys([]);
    setChosenSite(site?.cloud_id ?? null);
    setSiteName(site?.name ?? null);
    const start = resolveInitialStep(initialStep);
    setStep(start);
    setProjectSubstep(
      site || nextEdition === "data_center" ? "projects" : "site",
    );
  }, [
    open,
    savedEdition,
    configurationBaseUrl,
    oauthReady,
    patConnectAvailable,
    site,
    initialStep,
  ]);

  useEffect(() => {
    if (!open || step !== "projects" || projectSubstep !== "site") {
      return;
    }
    let ignore = false;
    const controller = new AbortController();
    setSitesView({ kind: "loading" });
    void (async () => {
      try {
        const page = await listSites({
          baseUrl: apiBaseUrl,
          signal: controller.signal,
        });
        if (!ignore) {
          setSitesView({ kind: "ready", sites: page.items });
        }
      } catch (err) {
        if (!ignore && !isAbortError(err)) {
          setSitesView({ kind: "error", message: actionErrorMessage(err) });
        }
      }
    })();
    return () => {
      ignore = true;
      controller.abort();
    };
  }, [open, step, projectSubstep, apiBaseUrl, listSites]);

  const canListProjects =
    dataCenter || chosenSite !== null || site?.cloud_id != null;

  useEffect(() => {
    if (
      !open ||
      step !== "projects" ||
      projectSubstep !== "projects" ||
      !canListProjects
    ) {
      return;
    }
    let ignore = false;
    const controller = new AbortController();
    setProjectsView({ kind: "loading" });
    void (async () => {
      try {
        const page = await listProjects({
          baseUrl: apiBaseUrl,
          startAt: 0,
          signal: controller.signal,
        });
        if (!ignore) {
          setProjectsView({
            kind: "ready",
            projects: page.items,
            nextStartAt: page.next_start_at ?? null,
          });
        }
      } catch (err) {
        if (!ignore && !isAbortError(err)) {
          setProjectsView({
            kind: "error",
            message: actionErrorMessage(err),
          });
        }
      }
    })();
    return () => {
      ignore = true;
      controller.abort();
    };
  }, [
    open,
    step,
    projectSubstep,
    canListProjects,
    apiBaseUrl,
    listProjects,
  ]);

  async function loadMoreProjects() {
    if (
      projectsView.kind !== "ready" ||
      projectsView.nextStartAt === null ||
      isBusy
    ) {
      return;
    }
    try {
      const page = await listProjects({
        baseUrl: apiBaseUrl,
        startAt: projectsView.nextStartAt,
      });
      setProjectsView({
        kind: "ready",
        projects: [...projectsView.projects, ...page.items],
        nextStartAt: page.next_start_at ?? null,
      });
    } catch (err) {
      if (!isAbortError(err)) {
        setProjectsView({ kind: "error", message: actionErrorMessage(err) });
      }
    }
  }

  function toggleKey(key: string) {
    setSelectedKeys((current) =>
      current.includes(key)
        ? current.filter((item) => item !== key)
        : [...current, key],
    );
  }

  function onBack() {
    setError(null);
    setRedirecting(false);
    if (step === "configure") {
      // Allow restarting edition choice even after a prior Cloud save +
      // abandoned OAuth left a saved edition on the workspace.
      if (canChangeEdition) {
        setStep("edition");
      }
      return;
    }
    if (step === "projects") {
      if (projectSubstep === "projects" && !dataCenter) {
        setProjectSubstep("site");
        return;
      }
      return;
    }
    if (step === "review") {
      setStep("projects");
      setProjectSubstep("projects");
    }
  }

  async function persistConfiguration(): Promise<JiraConfigurationResponse> {
    if (!edition) {
      throw new Error("Edition is required");
    }
    const next = await putConfiguration({
      baseUrl: apiBaseUrl,
      edition,
      jiraBaseUrl: edition === "data_center" ? baseUrl.trim() || null : null,
      expectedVersion: configurationVersion,
    });
    onConfigurationSaved(next);
    return next;
  }

  function selectEdition(next: JiraEdition) {
    setEdition(next);
    setError(null);
    // Cloud is OAuth-only; keep a stale PAT method from a prior DC choice
    // from blocking Continue on the Cloud configure step.
    if (next === "cloud") {
      setAuthMethod("oauth");
      setPatValue("");
      return;
    }
    // Prefer PAT for Data Center. Cloud oauth_ready must not default DC to
    // Atlassian 3LO — that path needs settings.jira_data_center.oauth.
    setAuthMethod("pat");
  }

  async function onContinueFromConfigure() {
    if (!edition) {
      return;
    }
    const method: JiraAuthMethod =
      edition === "cloud" ? "oauth" : authMethod;
    if (edition === "data_center" && baseUrl.trim().length === 0) {
      setError("Enter the Jira Data Center base URL.");
      return;
    }
    if (edition === "data_center" && method === "pat" && !showPat) {
      setError("Personal Access Token connect is not available.");
      return;
    }
    if (method === "oauth" && !showOauth && !notConfigured) {
      setError("Jira OAuth is not configured on the server.");
      return;
    }
    if (
      edition === "data_center" &&
      method === "pat" &&
      patValue.trim().length === 0
    ) {
      setError("Enter a Personal Access Token.");
      return;
    }

    setLocalBusy(true);
    setError(null);
    try {
      await persistConfiguration();
      if (method === "oauth") {
        setRedirecting(true);
        window.location.assign(jiraOAuthStartUrl(apiBaseUrl));
        return;
      }
      const status = await submitPat({
        baseUrl: apiBaseUrl,
        pat: patValue,
      });
      setPatValue("");
      onAuthenticated(status);
      setChosenSite(status.site?.cloud_id ?? null);
      setSiteName(status.site?.name ?? null);
      setProjectSubstep(
        status.mode === "data_center" || status.site ? "projects" : "site",
      );
      setStep("projects");
    } catch (err) {
      if (
        err instanceof ApiError &&
        err.code === "stale_configuration_version"
      ) {
        setError(actionErrorMessage(err));
      } else {
        setError(actionErrorMessage(err));
      }
    } finally {
      setLocalBusy(false);
    }
  }

  async function onUseSite() {
    if (!chosenSite) {
      return;
    }
    if (chosenSite === site?.cloud_id) {
      setProjectSubstep("projects");
      return;
    }
    setLocalBusy(true);
    setError(null);
    try {
      await selectSite({ baseUrl: apiBaseUrl, cloudId: chosenSite });
      const match =
        sitesView.kind === "ready"
          ? sitesView.sites.find((item) => item.cloud_id === chosenSite)
          : null;
      setSiteName(match?.name ?? chosenSite);
      setProjectSubstep("projects");
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      setLocalBusy(false);
    }
  }

  async function onFinalConnect() {
    setLocalBusy(true);
    setError(null);
    try {
      await saveSelection({
        baseUrl: apiBaseUrl,
        projectKeys: selectedKeys,
      });
      if (selectedKeys.length > 0) {
        await syncNow({ baseUrl: apiBaseUrl });
      }
      onComplete();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      setLocalBusy(false);
    }
  }

  function onContinue() {
    setError(null);
    if (step === "edition") {
      if (!edition) {
        return;
      }
      setStep("configure");
      return;
    }
    if (step === "configure") {
      void onContinueFromConfigure();
      return;
    }
    if (step === "projects") {
      if (projectSubstep === "site") {
        void onUseSite();
        return;
      }
      setStep("review");
      return;
    }
    void onFinalConnect();
  }

  const canGoBack =
    (step === "configure" && canChangeEdition) ||
    step === "review" ||
    (step === "projects" && projectSubstep === "projects" && !dataCenter);

  const continueDisabled =
    isBusy ||
    (step === "edition" && edition === null) ||
    (step === "configure" &&
      edition === "data_center" &&
      (baseUrl.trim().length === 0 ||
        (authMethod === "pat" && patValue.trim().length === 0))) ||
    (step === "projects" &&
      projectSubstep === "site" &&
      !chosenSite) ||
    (step === "projects" &&
      projectSubstep === "projects" &&
      selectedKeys.length === 0);

  const title =
    step === "edition"
      ? "Choose Jira edition"
      : step === "configure"
        ? "Configure connection"
        : step === "projects"
          ? projectSubstep === "site"
            ? "Choose a Jira site"
            : "Select projects"
          : "Review & connect";

  const description =
    step === "edition"
      ? "Only one Jira edition can be connected per workspace."
      : step === "configure"
        ? dataCenter
          ? "Enter your server URL and how this workspace should authenticate."
          : "Sign in with your Atlassian account to connect Jira Cloud."
        : step === "projects"
          ? projectSubstep === "site"
            ? "This Atlassian account can read more than one Jira Cloud site. Pick one."
            : `Issues from the selected projects on ${siteName ?? (dataCenter ? "your Jira Data Center" : "this site")} sync into the Hub.`
          : "Confirm the connection details before finishing setup.";

  const primaryLabel =
    step === "review"
      ? "Save"
      : step === "configure" && authMethod === "oauth"
        ? redirecting
          ? dataCenter
            ? "Redirecting…"
            : "Redirecting to Atlassian…"
          : "Continue"
        : "Continue";

  return (
    <DialogFrame
      open={open}
      titleId={titleId}
      descriptionId={descriptionId}
      panelClassName="kern-picker-dialog kern-jira-wizard"
      dismissDisabled={isBusy}
      onDismiss={onDismiss}
    >
      <div className="kern-picker-head">
        <div className="kern-picker-title-row">
          <div>
            <h2 id={titleId} className="kern-dialog-title">
              {title}
            </h2>
            <p id={descriptionId} className="kern-dialog-body">
              {description}
            </p>
          </div>
          <Button
            variant="ghost"
            className="kern-picker-close"
            aria-label="Close"
            disabled={isBusy}
            onClick={onDismiss}
          >
            <CloseGlyph />
          </Button>
        </div>
        <ol className="kern-jira-wizard-steps" aria-label="Setup steps">
          {(
            [
              ["edition", "Edition"],
              ["configure", "Configure"],
              ["projects", "Projects"],
              ["review", "Review"],
            ] as const
          ).map(([id, label]) => {
            const active = step === id;
            const order = ["edition", "configure", "projects", "review"] as const;
            const done = order.indexOf(step) > order.indexOf(id);
            return (
              <li
                key={id}
                className={
                  active
                    ? "kern-jira-wizard-step is-current"
                    : done
                      ? "kern-jira-wizard-step is-done"
                      : "kern-jira-wizard-step"
                }
                aria-current={active ? "step" : undefined}
              >
                {label}
              </li>
            );
          })}
        </ol>
      </div>

      {error ? (
        <div
          className="kern-settings-callout kern-settings-callout--error"
          role="alert"
        >
          <p>{error}</p>
        </div>
      ) : null}

      <div className="kern-jira-wizard-body">
        {step === "edition" ? (
          <div
            className="kern-jira-wizard-options"
            role="radiogroup"
            aria-label="Jira edition"
          >
            <label
              className={
                edition === "cloud"
                  ? "kern-jira-wizard-option is-selected"
                  : "kern-jira-wizard-option"
              }
            >
              <input
                type="radio"
                name="jira-wizard-edition"
                value="cloud"
                checked={edition === "cloud"}
                disabled={isBusy}
                onChange={() => selectEdition("cloud")}
              />
              <span className="kern-jira-wizard-option-copy">
                <strong>Jira Cloud</strong>
                <span>
                  Connect Atlassian Cloud with OAuth and sync projects from a
                  site your account can access.
                </span>
              </span>
            </label>
            <label
              className={
                edition === "data_center"
                  ? "kern-jira-wizard-option is-selected"
                  : "kern-jira-wizard-option"
              }
            >
              <input
                type="radio"
                name="jira-wizard-edition"
                value="data_center"
                checked={edition === "data_center"}
                disabled={isBusy}
                onChange={() => selectEdition("data_center")}
              />
              <span className="kern-jira-wizard-option-copy">
                <strong>Jira Data Center</strong>
                <span>
                  Connect a self-managed Jira server with OAuth or a Personal
                  Access Token for this workspace.
                </span>
              </span>
            </label>
          </div>
        ) : null}

        {step === "configure" ? (
          <div className="kern-jira-wizard-configure">
            {dataCenter ? (
              <div className="kern-settings-field">
                <label htmlFor="jira-wizard-base-url">Base URL</label>
                <input
                  id="jira-wizard-base-url"
                  className="kern-settings-input"
                  type="url"
                  name="jira-base-url"
                  value={baseUrl}
                  disabled={isBusy}
                  placeholder="https://jira.example.com"
                  onChange={(event) => setBaseUrl(event.target.value)}
                />
              </div>
            ) : (
              <p className="kern-settings-help">
                You will be redirected to Atlassian to authorize Kernector.
              </p>
            )}
            {dataCenter ? (
              <fieldset className="kern-settings-fieldset" disabled={isBusy}>
                <legend>Authentication</legend>
                {showOauth || showPat ? (
                  <div
                    className="kern-settings-radios"
                    role="radiogroup"
                    aria-label="Authentication"
                  >
                    {showOauth ? (
                      <label className="kern-settings-radio">
                        <input
                          type="radio"
                          name="jira-wizard-auth"
                          value="oauth"
                          checked={authMethod === "oauth"}
                          onChange={() => setAuthMethod("oauth")}
                        />
                        <span>OAuth</span>
                      </label>
                    ) : null}
                    {showPat ? (
                      <label className="kern-settings-radio">
                        <input
                          type="radio"
                          name="jira-wizard-auth"
                          value="pat"
                          checked={authMethod === "pat"}
                          onChange={() => setAuthMethod("pat")}
                        />
                        <span>Personal Access Token</span>
                      </label>
                    ) : null}
                  </div>
                ) : (
                  <p className="kern-settings-help" role="status">
                    Jira Data Center Hub connect is not configured on this
                    server.
                  </p>
                )}
              </fieldset>
            ) : null}
            {dataCenter && authMethod === "pat" && showPat ? (
              <div className="kern-settings-field">
                <label htmlFor="jira-wizard-pat" className="visually-hidden">
                  Personal Access Token
                </label>
                <input
                  id="jira-wizard-pat"
                  className="kern-settings-input"
                  type="password"
                  name="jira-dc-pat"
                  autoComplete="off"
                  value={patValue}
                  disabled={isBusy}
                  placeholder="Personal Access Token"
                  onChange={(event) => setPatValue(event.target.value)}
                />
              </div>
            ) : null}
          </div>
        ) : null}

        {step === "projects" && projectSubstep === "site" ? (
          <div
            className={
              sitesView.kind === "loading"
                ? "kern-picker-list is-loading"
                : "kern-picker-list"
            }
            role="radiogroup"
            aria-label="Jira sites"
          >
            {sitesView.kind === "loading" ? (
              <div className="kern-picker-loading">
                <Loader label="Loading Jira sites" />
              </div>
            ) : null}
            {sitesView.kind === "error" ? (
              <div
                className="kern-settings-callout kern-settings-callout--error"
                role="status"
              >
                <p>{sitesView.message}</p>
              </div>
            ) : null}
            {sitesView.kind === "ready" && sitesView.sites.length === 0 ? (
              <p role="status">
                No Jira Cloud sites are available for this account.
              </p>
            ) : null}
            {sitesView.kind === "ready"
              ? sitesView.sites.map((item) => {
                  const cloudId = item.cloud_id;
                  const checked = chosenSite === cloudId;
                  return (
                    <div
                      className={
                        checked
                          ? "kern-drive-item is-checked"
                          : "kern-drive-item"
                      }
                      key={cloudId}
                    >
                      <label className="kern-drive-item-select">
                        <input
                          type="radio"
                          name="jira-wizard-site"
                          checked={checked}
                          disabled={isBusy}
                          onChange={() => {
                            setChosenSite(cloudId);
                            setSiteName(item.name);
                          }}
                        />
                        <span className="kern-drive-item-copy">
                          <strong>{item.name}</strong>
                          <span className="kern-drive-item-meta">
                            {item.url}
                          </span>
                        </span>
                      </label>
                    </div>
                  );
                })
              : null}
          </div>
        ) : null}

        {step === "projects" && projectSubstep === "projects" ? (
          <div
            className={
              projectsView.kind === "loading"
                ? "kern-picker-list is-loading"
                : "kern-picker-list"
            }
            aria-label="Jira projects"
            role="group"
          >
            {projectsView.kind === "loading" ? (
              <div className="kern-picker-loading">
                <Loader label="Loading Jira projects" />
              </div>
            ) : null}
            {projectsView.kind === "error" ? (
              <div
                className="kern-settings-callout kern-settings-callout--error"
                role="status"
              >
                <p>{projectsView.message}</p>
              </div>
            ) : null}
            {projectsView.kind === "ready" &&
            projectsView.projects.length === 0 ? (
              <p role="status">
                {dataCenter
                  ? "No projects are visible to the configured token."
                  : "No projects are visible on this site."}
              </p>
            ) : null}
            {projectsView.kind === "ready"
              ? projectsView.projects.map((project) => {
                  const checked = selectedKeys.includes(project.key);
                  return (
                    <div
                      className={
                        checked
                          ? "kern-drive-item is-checked"
                          : "kern-drive-item"
                      }
                      key={project.key}
                    >
                      <label className="kern-drive-item-select">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={isBusy}
                          onChange={() => toggleKey(project.key)}
                        />
                        <span className="kern-drive-item-copy">
                          <strong>{project.name}</strong>
                          <span className="kern-drive-item-meta">
                            {project.key}
                          </span>
                        </span>
                      </label>
                    </div>
                  );
                })
              : null}
            {projectsView.kind === "ready" &&
            projectsView.nextStartAt !== null ? (
              <Button
                variant="secondary"
                disabled={isBusy}
                onClick={() => void loadMoreProjects()}
              >
                Load more
              </Button>
            ) : null}
          </div>
        ) : null}

        {step === "review" ? (
          <dl className="kern-jira-wizard-review">
            <div className="kern-sync-heading">
              <dt>Edition</dt>
              <dd>{editionLabel(edition)}</dd>
            </div>
            <div className="kern-sync-heading">
              <dt>{dataCenter ? "Server" : "Site"}</dt>
              <dd>
                {dataCenter
                  ? baseUrl.trim() || siteName || "Not set"
                  : siteName || "Not selected"}
              </dd>
            </div>
            <div className="kern-sync-heading">
              <dt>Authentication</dt>
              <dd>{authMethodLabel(authMethod)}</dd>
            </div>
            <div className="kern-sync-heading">
              <dt>Projects</dt>
              <dd>
                {selectedKeys.length > 0
                  ? selectedKeys.join(", ")
                  : "None selected"}
              </dd>
            </div>
          </dl>
        ) : null}
      </div>

      <div className="kern-picker-foot">
        {step === "projects" && projectSubstep === "projects" ? (
          <span aria-live="polite">{projectCountLabel(selectedKeys.length)}</span>
        ) : (
          <span />
        )}
        <div className="kern-dialog-actions">
          {canGoBack ? (
            <Button variant="ghost" disabled={isBusy} onClick={onBack}>
              Back
            </Button>
          ) : null}
          <Button variant="secondary" disabled={isBusy} onClick={onDismiss}>
            Cancel
          </Button>
          <Button disabled={continueDisabled} onClick={onContinue}>
            {primaryLabel}
          </Button>
        </div>
      </div>
    </DialogFrame>
  );
}
