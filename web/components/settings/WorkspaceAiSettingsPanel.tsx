"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { LoadingState } from "@/components/states/LoadingState";
import { Button } from "@/components/ui/Button";
import { SoftSelect } from "@/components/ui/SoftSelect";
import { ApiError, isAbortError } from "@/lib/api/errors";
import {
  createAiCredential,
  disableAiCredential,
  listAiCredentials,
  listAiProfiles,
  listAiProviders,
  putAiProfile,
  revokeAiCredential,
  rotateAiCredential,
  testAiCredential,
  type CredentialMetadataResponse,
  type CredentialTestResponse,
  type ProviderSettingsResponse,
  type PurposeProfileResponse,
  type WorkspaceAiApiOptions,
} from "@/lib/api/workspace-ai-settings";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";

export type WorkspaceAiSettingsPanelProps = {
  loadProviders?: (
    options?: WorkspaceAiApiOptions,
  ) => Promise<ProviderSettingsResponse[]>;
  loadCredentials?: (
    options?: WorkspaceAiApiOptions,
  ) => Promise<CredentialMetadataResponse[]>;
  loadProfiles?: (
    options?: WorkspaceAiApiOptions,
  ) => Promise<PurposeProfileResponse[]>;
  createCredential?: typeof createAiCredential;
  rotateCredential?: typeof rotateAiCredential;
  disableCredential?: typeof disableAiCredential;
  revokeCredential?: typeof revokeAiCredential;
  testCredential?: typeof testAiCredential;
  saveProfile?: typeof putAiProfile;
};

type PanelView =
  | { kind: "loading" }
  | { kind: "denied"; message: string }
  | { kind: "unavailable"; message: string }
  | { kind: "error"; message: string }
  | {
      kind: "ready";
      providers: ProviderSettingsResponse[];
      credentials: CredentialMetadataResponse[];
      profiles: PurposeProfileResponse[];
    };

type CredentialUiState =
  | "loading"
  | "unconfigured"
  | "configured"
  | "disabled"
  | "revoked"
  | "invalid-key"
  | "unavailable";

const PURPOSE_LABELS: Record<string, string> = {
  chat: "Chat",
  rewrite: "Rewrite",
  embedding: "Embedding",
  judge: "Judge",
};

function credentialState(
  row: CredentialMetadataResponse | undefined,
  probe: CredentialTestResponse["outcome"] | null,
): CredentialUiState {
  if (!row) {
    return "unconfigured";
  }
  if (row.status === "disabled") {
    return "disabled";
  }
  if (row.status === "revoked") {
    return "revoked";
  }
  if (probe === "invalid-key") {
    return "invalid-key";
  }
  if (probe === "unavailable") {
    return "unavailable";
  }
  if (probe === "configured" || row.status === "active") {
    return "configured";
  }
  return "unconfigured";
}

function stateLabel(state: CredentialUiState): string {
  switch (state) {
    case "configured":
      return "Configured";
    case "disabled":
      return "Disabled";
    case "revoked":
      return "Revoked";
    case "invalid-key":
      return "Invalid key";
    case "unavailable":
      return "Unavailable";
    case "loading":
      return "Loading";
    default:
      return "Not configured";
  }
}

export function WorkspaceAiSettingsPanel({
  loadProviders = listAiProviders,
  loadCredentials = listAiCredentials,
  loadProfiles = listAiProfiles,
  createCredential = createAiCredential,
  rotateCredential = rotateAiCredential,
  disableCredential = disableAiCredential,
  revokeCredential = revokeAiCredential,
  testCredential = testAiCredential,
  saveProfile = putAiProfile,
}: WorkspaceAiSettingsPanelProps) {
  const formId = useId();
  const secretRef = useRef<HTMLInputElement>(null);
  const [view, setView] = useState<PanelView>({ kind: "loading" });
  const [selectedProvider, setSelectedProvider] = useState<string | null>(null);
  const [modelId, setModelId] = useState("");
  const [purpose, setPurpose] = useState("chat");
  const [probeOutcome, setProbeOutcome] = useState<
    CredentialTestResponse["outcome"] | null
  >(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [csrfToken, setCsrfToken] = useState(
    () => getAuthSession()?.csrfToken ?? "",
  );

  useEffect(() => {
    return subscribeAuthSession(() => {
      setCsrfToken(getAuthSession()?.csrfToken ?? "");
    });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setView({ kind: "loading" });
    void (async () => {
      try {
        const [providers, credentials, profiles] = await Promise.all([
          loadProviders({ signal: controller.signal }),
          loadCredentials({ signal: controller.signal }),
          loadProfiles({ signal: controller.signal }),
        ]);
        if (controller.signal.aborted) {
          return;
        }
        setView({ kind: "ready", providers, credentials, profiles });
        setSelectedProvider((current) => current ?? providers[0]?.provider ?? null);
      } catch (error) {
        if (isAbortError(error) || controller.signal.aborted) {
          return;
        }
        if (error instanceof ApiError && error.status === 403) {
          setView({
            kind: "denied",
            message: "You do not have permission to manage workspace AI settings.",
          });
          return;
        }
        if (error instanceof ApiError && error.status === 503) {
          setView({
            kind: "unavailable",
            message: "Workspace AI settings are temporarily unavailable.",
          });
          return;
        }
        setView({
          kind: "error",
          message:
            error instanceof ApiError
              ? error.message
              : "Could not load workspace AI settings.",
        });
      }
    })();
    return () => controller.abort();
  }, [loadProviders, loadCredentials, loadProfiles]);

  async function reloadReady() {
    const [providers, credentials, profiles] = await Promise.all([
      loadProviders(),
      loadCredentials(),
      loadProfiles(),
    ]);
    setView({ kind: "ready", providers, credentials, profiles });
    setProbeOutcome(null);
  }

  function clearSecretField() {
    if (secretRef.current) {
      secretRef.current.value = "";
    }
  }

  async function onSaveCredential(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (view.kind !== "ready" || !selectedProvider || !csrfToken) {
      return;
    }
    const secret = secretRef.current?.value ?? "";
    if (!secret) {
      setActionError("API key is required.");
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      const existing = view.credentials.find(
        (row) => row.provider === selectedProvider && row.status === "active",
      );
      if (existing) {
        await rotateCredential(selectedProvider, secret, csrfToken);
      } else {
        await createCredential(selectedProvider, secret, csrfToken);
      }
      clearSecretField();
      await reloadReady();
    } catch (error) {
      setActionError(
        error instanceof ApiError
          ? error.message
          : "Could not save credential.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function onTest() {
    if (!selectedProvider || !csrfToken) {
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      const result = await testCredential(selectedProvider, csrfToken);
      setProbeOutcome(result.outcome);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        setProbeOutcome(null);
        setActionError("Credential is not active.");
      } else {
        setActionError(
          error instanceof ApiError ? error.message : "Credential test failed.",
        );
      }
    } finally {
      setBusy(false);
    }
  }

  async function onDisable() {
    if (!selectedProvider || !csrfToken) {
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      await disableCredential(selectedProvider, csrfToken);
      await reloadReady();
    } catch (error) {
      setActionError(
        error instanceof ApiError ? error.message : "Could not disable credential.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function onRevoke() {
    if (!selectedProvider || !csrfToken) {
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      await revokeCredential(selectedProvider, csrfToken);
      clearSecretField();
      await reloadReady();
    } catch (error) {
      setActionError(
        error instanceof ApiError ? error.message : "Could not revoke credential.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function onSavePurpose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (view.kind !== "ready" || !selectedProvider || !csrfToken) {
      return;
    }
    const credential = view.credentials.find(
      (row) => row.provider === selectedProvider && row.status === "active",
    );
    setBusy(true);
    setActionError(null);
    try {
      await saveProfile(
        purpose,
        {
          provider: selectedProvider,
          model_id: modelId,
          credential_id: credential?.credential_id ?? null,
        },
        csrfToken,
      );
      await reloadReady();
    } catch (error) {
      setActionError(
        error instanceof ApiError ? error.message : "Could not save purpose profile.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (view.kind === "loading") {
    return (
      <div className="kern-settings" aria-busy="true">
        <h1>Workspace AI</h1>
        <div className="kern-content-state">
          <LoadingState label="Loading workspace AI settings" />
        </div>
      </div>
    );
  }

  if (view.kind === "denied") {
    return (
      <section className="kern-settings" aria-labelledby={`${formId}-denied`}>
        <h1 id={`${formId}-denied`}>Workspace AI</h1>
        <p className="kern-settings-lead" role="status" aria-label={view.message}>
          {view.message}
        </p>
      </section>
    );
  }

  if (view.kind === "unavailable" || view.kind === "error") {
    return (
      <section className="kern-settings">
        <h1>Workspace AI</h1>
        <div
          className="kern-settings-callout kern-settings-callout--error"
          role="alert"
        >
          {view.message}
        </div>
      </section>
    );
  }

  const providerMeta = view.providers.find(
    (item) => item.provider === selectedProvider,
  );
  const credential = view.credentials.find(
    (row) => row.provider === selectedProvider,
  );
  const uiState = credentialState(credential, probeOutcome);
  const integrationReady = providerMeta?.integration_available === true;
  const purposes = providerMeta?.supported_purposes ?? [];

  return (
    <section className="kern-settings">
      <h1>Workspace AI</h1>
      <p className="kern-settings-lead">
        Connect company-owned AI credentials and purpose profiles for this
        workspace. API keys are never stored in the browser.
      </p>

      <fieldset className="kern-settings-fieldset">
        <legend>Provider</legend>
        <div
          className="kern-settings-radios"
          role="radiogroup"
          aria-label="AI provider"
        >
          {view.providers.map((item) => {
            const unavailable = !item.integration_available;
            return (
              <label key={item.provider} className="kern-settings-radio">
                <input
                  type="radio"
                  name="ai-provider"
                  value={item.provider}
                  checked={selectedProvider === item.provider}
                  disabled={unavailable}
                  onChange={() => {
                    setSelectedProvider(item.provider);
                    setProbeOutcome(null);
                    setActionError(null);
                    clearSecretField();
                  }}
                />
                <span>
                  {item.provider}
                  {unavailable ? " (coming later)" : ""}
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>

      {selectedProvider && providerMeta ? (
        <div className="kern-settings-stack">
          <p role="status" aria-live="polite">
            Status: {stateLabel(uiState)}
            {credential?.key_hint ? ` · hint …${credential.key_hint}` : ""}
          </p>

          {!integrationReady ? (
            <div
              className="kern-settings-callout kern-settings-callout--warn"
              role="status"
            >
              This provider integration is not available yet. Credentials cannot
              be tested until its Settings Story registers support.
            </div>
          ) : null}

          <form
            className="kern-settings-stack"
            onSubmit={onSaveCredential}
            aria-labelledby={`${formId}-cred`}
          >
            <h2 id={`${formId}-cred`}>Credential</h2>
            <div className="kern-settings-field">
              <label htmlFor={`${formId}-secret`}>API key</label>
              <input
                id={`${formId}-secret`}
                ref={secretRef}
                className="kern-settings-input"
                type="password"
                name="ai-api-key"
                autoComplete="off"
                spellCheck={false}
                disabled={busy || !integrationReady}
                aria-describedby={`${formId}-secret-help`}
              />
              <p id={`${formId}-secret-help`} className="kern-settings-hint">
                Write-only. The key is sent to the server and never kept in
                browser storage.
              </p>
            </div>
            <div className="kern-settings-actions">
              <Button type="submit" disabled={busy || !integrationReady}>
                {credential?.status === "active" ? "Rotate key" : "Save key"}
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={busy || !credential || credential.status !== "active"}
                onClick={() => void onTest()}
              >
                Test connection
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={busy || credential?.status !== "active"}
                onClick={() => void onDisable()}
              >
                Disable
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={busy || credential?.status !== "active"}
                onClick={() => void onRevoke()}
              >
                Revoke
              </Button>
            </div>
          </form>

          <form
            className="kern-settings-stack"
            onSubmit={onSavePurpose}
            aria-labelledby={`${formId}-purpose`}
          >
            <h2 id={`${formId}-purpose`}>Purpose profile</h2>
            {purposes.length > 0 ? (
              <SoftSelect
                id={`${formId}-purpose-select`}
                label="Purpose"
                value={PURPOSE_LABELS[purpose] ?? purpose}
                options={purposes.map((item) => PURPOSE_LABELS[item] ?? item)}
                onChange={(label) => {
                  const next =
                    purposes.find(
                      (item) => (PURPOSE_LABELS[item] ?? item) === label,
                    ) ?? purpose;
                  setPurpose(next);
                }}
              />
            ) : (
              <p className="kern-settings-hint">
                No purposes are advertised for this provider.
              </p>
            )}
            <div className="kern-settings-field">
              <label htmlFor={`${formId}-model`}>Model id</label>
              <input
                id={`${formId}-model`}
                className="kern-settings-input"
                value={modelId}
                onChange={(event) => setModelId(event.target.value)}
                disabled={busy}
                required
              />
            </div>
            <Button type="submit" disabled={busy || !modelId.trim()}>
              Save purpose profile
            </Button>
          </form>

          {actionError ? (
            <div
              className="kern-settings-callout kern-settings-callout--error"
              role="alert"
            >
              {actionError}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
