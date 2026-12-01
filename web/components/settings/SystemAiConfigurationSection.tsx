"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api/errors";
import {
  getSystemAiSettings,
  putSystemAiSettings,
  type SystemAiApiOptions,
  type SystemAiSettingsResponse,
  type SystemAiSettingsUpdate,
} from "@/lib/api/system-ai";

export type SystemAiConfigurationSectionProps = {
  apiBaseUrl: string;
  csrfToken: string;
  loadSystemAi?: (
    options: SystemAiApiOptions,
  ) => Promise<SystemAiSettingsResponse>;
  saveSystemAi?: (
    csrfToken: string,
    body: SystemAiSettingsUpdate,
    options: SystemAiApiOptions,
  ) => Promise<SystemAiSettingsResponse>;
};

type FormState = {
  primaryProvider: "openrouter" | "ollama";
  providerBaseUrl: string;
  defaultChatModel: string;
  allowedChatModels: string;
  embeddingModel: string;
  providerTimeout: string;
  ollamaBaseUrl: string;
  ollamaDefaultModel: string;
  ollamaTimeout: string;
  ollamaProbeTimeout: string;
  openrouterApiKey: string;
};

const EMPTY_FORM: FormState = {
  primaryProvider: "openrouter",
  providerBaseUrl: "",
  defaultChatModel: "",
  allowedChatModels: "",
  embeddingModel: "",
  providerTimeout: "60",
  ollamaBaseUrl: "",
  ollamaDefaultModel: "",
  ollamaTimeout: "",
  ollamaProbeTimeout: "",
  openrouterApiKey: "",
};

function formFromView(view: SystemAiSettingsResponse): FormState {
  return {
    primaryProvider:
      view.primary_provider === "ollama" ? "ollama" : "openrouter",
    providerBaseUrl: view.provider_base_url ?? "",
    defaultChatModel: view.default_chat_model ?? "",
    allowedChatModels: view.allowed_chat_models.join(", "),
    embeddingModel: view.embedding_model ?? "",
    providerTimeout: String(view.provider_timeout ?? 60),
    ollamaBaseUrl: view.ollama_base_url ?? "",
    ollamaDefaultModel: view.ollama_default_model ?? "",
    ollamaTimeout:
      view.ollama_timeout === null || view.ollama_timeout === undefined
        ? ""
        : String(view.ollama_timeout),
    ollamaProbeTimeout:
      view.ollama_probe_timeout === null ||
      view.ollama_probe_timeout === undefined
        ? ""
        : String(view.ollama_probe_timeout),
    openrouterApiKey: "",
  };
}

function parseAllowed(raw: string): string[] {
  return raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function parseOptionalNumber(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
}

export function SystemAiConfigurationSection({
  apiBaseUrl,
  csrfToken,
  loadSystemAi = getSystemAiSettings,
  saveSystemAi = putSystemAiSettings,
}: SystemAiConfigurationSectionProps) {
  const [view, setView] = useState<SystemAiSettingsResponse | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const keyInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    void loadSystemAi({ baseUrl: apiBaseUrl, signal: controller.signal })
      .then((next) => {
        setView(next);
        setForm(formFromView(next));
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        if (caught instanceof ApiError) {
          setError(
            caught.status === 503
              ? "System AI settings are temporarily unavailable."
              : caught.detail || caught.title,
          );
          return;
        }
        setError("Could not load System AI configuration.");
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => {
      controller.abort();
      setForm((current) => ({ ...current, openrouterApiKey: "" }));
    };
  }, [apiBaseUrl, loadSystemAi]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    const allowed = parseAllowed(form.allowedChatModels);
    const timeout = Number(form.providerTimeout);
    const body: SystemAiSettingsUpdate = {
      primary_provider: form.primaryProvider,
      provider_base_url: form.providerBaseUrl.trim() || null,
      default_chat_model: form.defaultChatModel.trim(),
      allowed_chat_models: allowed,
      embedding_model: form.embeddingModel.trim(),
      provider_timeout: timeout,
      ollama_base_url:
        form.primaryProvider === "ollama"
          ? form.ollamaBaseUrl.trim() || null
          : null,
      ollama_default_model:
        form.primaryProvider === "ollama"
          ? form.ollamaDefaultModel.trim() || null
          : null,
      ollama_timeout:
        form.primaryProvider === "ollama"
          ? parseOptionalNumber(form.ollamaTimeout)
          : null,
      ollama_probe_timeout:
        form.primaryProvider === "ollama"
          ? parseOptionalNumber(form.ollamaProbeTimeout)
          : null,
      openrouter_api_key: form.openrouterApiKey.trim() || null,
    };
    try {
      const next = await saveSystemAi(csrfToken, body, { baseUrl: apiBaseUrl });
      setView(next);
      setForm(formFromView(next));
      if (keyInputRef.current) {
        keyInputRef.current.value = "";
      }
    } catch (caught: unknown) {
      if (caught instanceof ApiError) {
        setError(
          caught.status === 503
            ? "System AI settings are temporarily unavailable."
            : caught.detail || caught.title,
        );
      } else {
        setError("Could not save System AI configuration.");
      }
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <section
        className="kern-settings-stack"
        aria-label="System AI Configuration"
      >
        <h2>System AI Configuration</h2>
        <p role="status">Loading System AI configuration…</p>
      </section>
    );
  }

  const credentialStatus = view?.openrouter_credential_status ?? "missing";
  const keyHint = view?.openrouter_credential_key_hint ?? null;

  return (
    <section
      className="kern-settings-stack"
      aria-label="System AI Configuration"
    >
      <h2>System AI Configuration</h2>
      <p className="kern-settings-hint">
        Company-wide AI defaults for this deployment. Rewrite inherits chat;
        embedding uses the selected embedding model; judge is unavailable in
        v1.
      </p>
      <p className="kern-settings-hint" role="status">
        Persistence: {view?.configured ? "configured" : "not configured yet"}.
        Stored keys are not validated against the provider here.
      </p>
      <div
        className={`kern-settings-callout kern-settings-callout--${
          credentialStatus === "active" ? "warn" : "error"
        }`}
        role="status"
      >
        OpenRouter credential: {credentialStatus}
        {keyHint ? ` (hint …${keyHint})` : ""}
      </div>
      {error ? (
        <div className="kern-settings-callout kern-settings-callout--error">
          <div role="alert">{error}</div>
        </div>
      ) : null}
      <form className="kern-settings-stack" onSubmit={onSubmit}>
        <fieldset className="kern-settings-fieldset">
          <legend>Primary provider</legend>
          <div className="kern-settings-radio-row">
            {(["openrouter", "ollama"] as const).map((provider) => (
              <label key={provider} className="kern-settings-radio">
                <input
                  type="radio"
                  name="system-ai-provider"
                  value={provider}
                  checked={form.primaryProvider === provider}
                  onChange={() =>
                    setForm((current) => ({
                      ...current,
                      primaryProvider: provider,
                    }))
                  }
                />
                <span>
                  {provider === "openrouter" ? "OpenRouter" : "Ollama"}
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        {form.primaryProvider === "openrouter" ? (
          <div className="kern-settings-field">
            <label htmlFor="system-ai-base-url">Provider base URL</label>
            <input
              id="system-ai-base-url"
              className="kern-settings-input"
              type="url"
              value={form.providerBaseUrl}
              onChange={(event) =>
                setForm((current) => ({
                  ...current,
                  providerBaseUrl: event.target.value,
                }))
              }
            />
          </div>
        ) : null}

        <div className="kern-settings-field">
          <label htmlFor="system-ai-openrouter-key">
            OpenRouter API key (also required for embeddings)
          </label>
          <input
            id="system-ai-openrouter-key"
            ref={keyInputRef}
            className="kern-settings-input"
            type="password"
            autoComplete="off"
            value={form.openrouterApiKey}
            placeholder={
              keyHint ? `Stored hint …${keyHint}` : "Enter a new API key"
            }
            onChange={(event) =>
              setForm((current) => ({
                ...current,
                openrouterApiKey: event.target.value,
              }))
            }
          />
          <p className="kern-settings-hint">
            Write-only. Leave blank to keep the current key. Never paste the
            stored hint back as a credential.
          </p>
        </div>

        <div className="kern-settings-field">
          <label htmlFor="system-ai-default-chat">Default chat model</label>
          <input
            id="system-ai-default-chat"
            className="kern-settings-input"
            type="text"
            value={form.defaultChatModel}
            onChange={(event) =>
              setForm((current) => ({
                ...current,
                defaultChatModel: event.target.value,
              }))
            }
            required
          />
        </div>

        <div className="kern-settings-field">
          <label htmlFor="system-ai-allowed-chat">
            Allowed chat models (comma-separated)
          </label>
          <input
            id="system-ai-allowed-chat"
            className="kern-settings-input"
            type="text"
            value={form.allowedChatModels}
            onChange={(event) =>
              setForm((current) => ({
                ...current,
                allowedChatModels: event.target.value,
              }))
            }
            required
          />
        </div>

        <div className="kern-settings-field">
          <label htmlFor="system-ai-embedding">Embedding model</label>
          <input
            id="system-ai-embedding"
            className="kern-settings-input"
            type="text"
            value={form.embeddingModel}
            onChange={(event) =>
              setForm((current) => ({
                ...current,
                embeddingModel: event.target.value,
              }))
            }
            required
          />
        </div>

        <div className="kern-settings-field">
          <label htmlFor="system-ai-timeout">Provider timeout (seconds)</label>
          <input
            id="system-ai-timeout"
            className="kern-settings-input"
            type="number"
            min={0.1}
            step={0.1}
            value={form.providerTimeout}
            onChange={(event) =>
              setForm((current) => ({
                ...current,
                providerTimeout: event.target.value,
              }))
            }
            required
          />
        </div>

        {form.primaryProvider === "ollama" ? (
          <>
            <div className="kern-settings-field">
              <label htmlFor="system-ai-ollama-url">Ollama base URL</label>
              <input
                id="system-ai-ollama-url"
                className="kern-settings-input"
                type="url"
                value={form.ollamaBaseUrl}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    ollamaBaseUrl: event.target.value,
                  }))
                }
                required
              />
            </div>
            <div className="kern-settings-field">
              <label htmlFor="system-ai-ollama-model">Ollama default model</label>
              <input
                id="system-ai-ollama-model"
                className="kern-settings-input"
                type="text"
                value={form.ollamaDefaultModel}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    ollamaDefaultModel: event.target.value,
                  }))
                }
                required
              />
            </div>
            <div className="kern-settings-field">
              <label htmlFor="system-ai-ollama-timeout">Ollama timeout</label>
              <input
                id="system-ai-ollama-timeout"
                className="kern-settings-input"
                type="number"
                min={0.1}
                step={0.1}
                value={form.ollamaTimeout}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    ollamaTimeout: event.target.value,
                  }))
                }
              />
            </div>
            <div className="kern-settings-field">
              <label htmlFor="system-ai-ollama-probe-timeout">
                Ollama probe timeout
              </label>
              <input
                id="system-ai-ollama-probe-timeout"
                className="kern-settings-input"
                type="number"
                min={0.1}
                step={0.1}
                value={form.ollamaProbeTimeout}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    ollamaProbeTimeout: event.target.value,
                  }))
                }
              />
            </div>
          </>
        ) : null}

        <Button type="submit" disabled={saving}>
          {saving ? "Saving…" : "Save System AI configuration"}
        </Button>
      </form>
    </section>
  );
}
