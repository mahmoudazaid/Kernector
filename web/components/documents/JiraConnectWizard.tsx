"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { DialogFrame } from "@/components/ui/DialogFrame";
import { ApiError, isAbortError } from "@/lib/api/errors";
import {
  jiraOAuthStartUrl,
  type JiraConfigurationResponse,
  type JiraStatusResponse,
  type PutJiraConfigurationOptions,
  type SubmitJiraPatOptions,
} from "@/lib/api/connectors";

export type JiraEdition = "cloud" | "data_center";
/** @deprecated Kept for call-site compatibility; the connect modal is single-step. */
export type JiraWizardStep = "edition" | "configure" | "projects";

export type JiraConnectWizardProps = {
  open: boolean;
  apiBaseUrl: string;
  savedEdition: JiraEdition | null;
  canChangeEdition?: boolean;
  configurationVersion: number;
  configurationBaseUrl: string | null;
  /**
   * When true, Data Center OAuth env is configured (independent of saved edition).
   * Do not reuse Cloud ``oauth_ready`` here.
   */
  dcOauthReady?: boolean;
  /** @deprecated UI always shows DC fields; retained for call-site compatibility. */
  patConnectAvailable?: boolean;
  /** @deprecated UI always shows DC fields; retained for call-site compatibility. */
  notConfigured?: boolean;
  busy?: boolean;
  putConfiguration: (
    options: PutJiraConfigurationOptions,
  ) => Promise<JiraConfigurationResponse>;
  submitPat: (options: SubmitJiraPatOptions) => Promise<JiraStatusResponse>;
  onConfigurationSaved: (next: JiraConfigurationResponse) => void;
  onAuthenticated: (status: JiraStatusResponse) => void;
  onDismiss: () => void;
};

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

function PasswordVisibilityIcon({ visible }: { visible: boolean }) {
  if (visible) {
    return (
      <svg
        className="kern-credential-mask__action-icon"
        viewBox="0 0 20 20"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M3 3l14 14M9.1 5.2A7.6 7.6 0 0 1 10 5c4.2 0 7.2 3.4 8.2 5-.4.6-1.1 1.5-2.1 2.4M6.2 6.3C4.4 7.5 3.3 9 2.8 10c1 1.6 4 5 7.2 5 1.1 0 2.1-.3 3-.8"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M8.2 8.3a2.5 2.5 0 0 0 3.5 3.5"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
        />
      </svg>
    );
  }
  return (
    <svg
      className="kern-credential-mask__action-icon"
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M2.8 10C3.8 8.4 6.8 5 10 5s6.2 3.4 7.2 5c-1 1.6-4 5-7.2 5S3.8 11.6 2.8 10Z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <circle cx="10" cy="10" r="2.5" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

export function JiraConnectWizard({
  open,
  apiBaseUrl,
  savedEdition,
  canChangeEdition = true,
  configurationVersion,
  configurationBaseUrl,
  dcOauthReady = false,
  busy = false,
  putConfiguration,
  submitPat,
  onConfigurationSaved,
  onAuthenticated,
  onDismiss,
}: JiraConnectWizardProps) {
  const titleId = useId();
  const descriptionId = useId();

  const [edition, setEdition] = useState<JiraEdition | null>(null);
  const [baseUrl, setBaseUrl] = useState(configurationBaseUrl ?? "");
  const [patValue, setPatValue] = useState("");
  const [showPat, setShowPat] = useState(false);
  const [localBusy, setLocalBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [redirecting, setRedirecting] = useState(false);

  const isBusy = busy || localBusy || redirecting;

  const wasOpenRef = useRef(false);
  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      return;
    }
    if (wasOpenRef.current) {
      return;
    }
    wasOpenRef.current = true;
    setEdition(null);
    setBaseUrl(configurationBaseUrl ?? "");
    setPatValue("");
    setShowPat(false);
    setError(null);
    setRedirecting(false);
    setLocalBusy(false);
  }, [open, configurationBaseUrl]);

  function selectEdition(next: JiraEdition) {
    if (!canChangeEdition && savedEdition && next !== savedEdition) {
      return;
    }
    setEdition(next);
    setError(null);
    if (next === "cloud") {
      setPatValue("");
      setShowPat(false);
    }
  }

  async function persistConfiguration(
    nextEdition: JiraEdition,
  ): Promise<JiraConfigurationResponse> {
    const next = await putConfiguration({
      baseUrl: apiBaseUrl,
      edition: nextEdition,
      jiraBaseUrl:
        nextEdition === "data_center" ? baseUrl.trim() || null : null,
      expectedVersion: configurationVersion,
    });
    onConfigurationSaved(next);
    return next;
  }

  async function startOAuth(nextEdition: JiraEdition) {
    if (nextEdition === "data_center" && baseUrl.trim().length === 0) {
      setError("Enter the Jira Data Center base URL.");
      return;
    }
    setLocalBusy(true);
    setError(null);
    try {
      await persistConfiguration(nextEdition);
      setRedirecting(true);
      window.location.assign(jiraOAuthStartUrl(apiBaseUrl));
    } catch (err) {
      setError(actionErrorMessage(err));
      setLocalBusy(false);
    }
  }

  async function connectWithPat() {
    if (baseUrl.trim().length === 0) {
      setError("Enter the Jira Data Center base URL.");
      return;
    }
    if (patValue.trim().length === 0) {
      setError("Enter a Personal Access Token.");
      return;
    }

    setLocalBusy(true);
    setError(null);
    try {
      await persistConfiguration("data_center");
      const status = await submitPat({
        baseUrl: apiBaseUrl,
        pat: patValue,
      });
      setPatValue("");
      setShowPat(false);
      onAuthenticated(status);
    } catch (err) {
      setError(actionErrorMessage(err));
      setShowPat(false);
    } finally {
      setLocalBusy(false);
    }
  }

  const cloudSelected = edition === "cloud";
  const dcSelected = edition === "data_center";
  const dcOAuthAvailable = dcSelected && dcOauthReady;
  const patConnectDisabled =
    isBusy ||
    !dcSelected ||
    baseUrl.trim().length === 0 ||
    patValue.trim().length === 0;
  const oauthConnectDisabled =
    isBusy ||
    edition === null ||
    (dcSelected && baseUrl.trim().length === 0);

  return (
    <DialogFrame
      open={open}
      titleId={titleId}
      descriptionId={descriptionId}
      panelClassName="kern-dialog kern-jira-connect"
      dismissDisabled={isBusy}
      onDismiss={onDismiss}
    >
      <div className="kern-jira-connect-header">
        <div className="kern-picker-title-row">
          <div>
            <h2 id={titleId} className="kern-dialog-title">
              Connect Jira
            </h2>
            <p id={descriptionId} className="kern-dialog-body">
              Choose Cloud or Data Center. Only one edition can be connected per
              workspace.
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
      </div>

      <div className="kern-jira-connect-body">
        {error ? (
          <div
            className="kern-settings-callout kern-settings-callout--error"
            role="alert"
          >
            <p>{error}</p>
          </div>
        ) : null}

        <div
          className="kern-jira-wizard-options"
          role="radiogroup"
          aria-label="Jira edition"
        >
          <label
            className={
              cloudSelected
                ? "kern-jira-wizard-option is-selected"
                : "kern-jira-wizard-option"
            }
          >
            <input
              type="radio"
              name="jira-connect-edition"
              value="cloud"
              checked={cloudSelected}
              disabled={
                isBusy || (!canChangeEdition && savedEdition === "data_center")
              }
              onChange={() => selectEdition("cloud")}
            />
            <span className="kern-jira-wizard-option-copy">
              <strong>Jira Cloud</strong>
              <span>
                Sign in with Atlassian and sync projects from a site your account
                can access.
              </span>
            </span>
          </label>

          <label
            className={
              dcSelected
                ? "kern-jira-wizard-option is-selected"
                : "kern-jira-wizard-option"
            }
          >
            <input
              type="radio"
              name="jira-connect-edition"
              value="data_center"
              checked={dcSelected}
              disabled={
                isBusy || (!canChangeEdition && savedEdition === "cloud")
              }
              onChange={() => selectEdition("data_center")}
            />
            <span className="kern-jira-wizard-option-copy">
              <strong>Jira Data Center</strong>
              <span>
                {dcOauthReady
                  ? "Connect a self-managed Jira server with OAuth or a Personal Access Token."
                  : "Connect a self-managed Jira server with a Personal Access Token."}
              </span>
            </span>
          </label>
        </div>

        <div className="kern-jira-connect-content" aria-live="polite">
          {cloudSelected ? (
            <p className="kern-settings-help">
              Connect with Atlassian to authorize Kernector for Jira Cloud. You
              will choose projects after the connection is established.
            </p>
          ) : null}

          {dcSelected ? (
            <div className="kern-jira-wizard-configure">
              <div className="kern-settings-field">
                <label htmlFor="jira-connect-base-url">Base URL</label>
                <input
                  id="jira-connect-base-url"
                  className="kern-settings-input"
                  type="url"
                  name="jira-base-url"
                  value={baseUrl}
                  disabled={isBusy}
                  placeholder="https://jira.example.com"
                  onChange={(event) => setBaseUrl(event.target.value)}
                />
              </div>
              <div className="kern-settings-field">
                <label htmlFor="jira-connect-pat">Personal Access Token</label>
                <div className="kern-credential-mask-field">
                  <input
                    id="jira-connect-pat"
                    className="kern-settings-input kern-credential-mask-input"
                    type={showPat ? "text" : "password"}
                    name="jira-dc-pat"
                    autoComplete="off"
                    value={patValue}
                    disabled={isBusy}
                    placeholder="Personal Access Token"
                    onChange={(event) => setPatValue(event.target.value)}
                  />
                  <button
                    type="button"
                    className="kern-credential-mask__action"
                    aria-label={showPat ? "Hide password" : "Show password"}
                    aria-pressed={showPat}
                    disabled={isBusy}
                    onClick={() => setShowPat((current) => !current)}
                  >
                    <PasswordVisibilityIcon visible={showPat} />
                  </button>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      </div>

      <div className="kern-jira-connect-footer kern-dialog-actions">
        <Button variant="secondary" disabled={isBusy} onClick={onDismiss}>
          Cancel
        </Button>
        {cloudSelected ? (
          <Button
            disabled={oauthConnectDisabled}
            onClick={() => void startOAuth("cloud")}
          >
            {redirecting ? "Redirecting…" : "Connect"}
          </Button>
        ) : null}
        {dcOAuthAvailable ? (
          <Button
            variant="secondary"
            disabled={oauthConnectDisabled}
            onClick={() => void startOAuth("data_center")}
          >
            {redirecting ? "Redirecting…" : "Connect with OAuth"}
          </Button>
        ) : null}
        {dcSelected ? (
          <Button
            disabled={patConnectDisabled}
            onClick={() => void connectWithPat()}
          >
            Connect
          </Button>
        ) : null}
      </div>
    </DialogFrame>
  );
}
