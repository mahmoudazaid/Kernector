"use client";

import { useState, useSyncExternalStore } from "react";
import { LoadingState } from "@/components/states/LoadingState";
import { Button } from "@/components/ui/Button";
import type {
  GetRuntimeSettingsOptions,
  RuntimeSettingsResponse,
} from "@/lib/api/settings";
import {
  loadGenerationSettings,
  loadRuntimeSettings,
  saveGenerationSettings,
  saveRuntimeSettings,
} from "@/lib/settings/runtime-settings-storage";
import {
  SETTINGS_CATALOG_UNAVAILABLE,
  useRuntimeCatalog,
} from "@/lib/settings/use-runtime-catalog";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";
import Link from "next/link";

export type SettingsPanelProps = {
  apiBaseUrl: string;
  loadCatalog?: (
    options: GetRuntimeSettingsOptions,
  ) => Promise<RuntimeSettingsResponse>;
  /** @deprecated Ollama probing removed from Generation parameters (#531). */
  probeOllama?: unknown;
};

type CatalogView =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; catalog: RuntimeSettingsResponse };

function clampSetting(
  def: { min_value: number; max_value: number },
  value: number,
): number {
  return Math.min(def.max_value, Math.max(def.min_value, value));
}

function knobsFromCatalog(
  catalog: RuntimeSettingsResponse,
  stored: Record<string, number> | null,
): Record<string, number> {
  const next: Record<string, number> = {};
  for (const def of catalog.model_settings) {
    const raw = stored?.[def.key];
    next[def.key] =
      typeof raw === "number" ? clampSetting(def, raw) : def.default;
  }
  return next;
}

function persistKnobs(
  settings: Record<string, number>,
  userId: string | null,
): void {
  if (userId === null) {
    // Keep legacy localStorage shape for anonymous Chat until S6; ignore provider/model.
    const previous = loadRuntimeSettings();
    saveRuntimeSettings({
      provider: previous?.provider ?? "openrouter",
      model: previous?.model ?? "",
      settings,
    });
    return;
  }
  saveGenerationSettings(userId, settings);
}

/**
 * Personal generation knobs only (#531). Provider/model live under AI Providers / Defaults.
 */
export function SettingsPanel({
  apiBaseUrl,
  loadCatalog,
}: SettingsPanelProps) {
  const {
    catalog,
    error: catalogError,
    loading: catalogLoading,
    reload,
  } = useRuntimeCatalog(apiBaseUrl, loadCatalog);
  const auth = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );
  const [knobs, setKnobs] = useState<Record<string, number> | null>(null);
  const [knobsForCatalog, setKnobsForCatalog] =
    useState<RuntimeSettingsResponse | null>(null);
  const [seededForUserId, setSeededForUserId] = useState<
    string | null | undefined
  >(undefined);

  const authUserKey = auth.user?.user_id ?? null;
  const prefsReady = auth.preferencesStatus === "ready";
  const needsReseed =
    catalog !== null &&
    prefsReady &&
    (catalog !== knobsForCatalog || seededForUserId !== authUserKey);

  if (needsReseed) {
    if (catalog) {
      const storedLocal = loadRuntimeSettings();
      const storedKnobs =
        (authUserKey !== null
          ? loadGenerationSettings(authUserKey)
          : null) ??
        storedLocal?.settings ??
        null;
      const next = knobsFromCatalog(catalog, storedKnobs);
      setKnobs(next);
      setKnobsForCatalog(catalog);
      setSeededForUserId(authUserKey);
      persistKnobs(next, authUserKey);
    } else {
      setKnobs(null);
      setKnobsForCatalog(null);
    }
  }

  const catalogView: CatalogView = catalogError
    ? { kind: "error", message: catalogError }
    : catalogLoading
      ? { kind: "loading" }
      : catalog
        ? { kind: "ready", catalog }
        : { kind: "loading" };

  if (catalogView.kind === "loading" || !prefsReady) {
    return (
      <div aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading settings" />
        </div>
      </div>
    );
  }

  if (catalogView.kind === "error" || !knobs || !catalog) {
    return (
      <div className="kern-settings" role="alert">
        <h1>Generation parameters</h1>
        <p className="kern-settings-lead">
          {catalogView.kind === "error"
            ? catalogView.message
            : SETTINGS_CATALOG_UNAVAILABLE}
        </p>
        <Button
          variant="secondary"
          disabled={catalogLoading}
          onClick={() => reload()}
        >
          {catalogLoading ? "Checking…" : "Retry"}
        </Button>
      </div>
    );
  }

  return (
    <div className="kern-settings">
      <h1>Generation parameters</h1>
      <p className="kern-settings-lead">
        Personal Temperature, Max Tokens, and Top P for grounded chat in this
        browser. Deployment providers and models are configured under{" "}
        <Link href="/settings/providers">AI Providers</Link> and{" "}
        <Link href="/settings/ai-defaults">AI Defaults</Link>.
      </p>

      <div className="kern-settings-stack">
        {catalog.model_settings.map((def) => {
          const current = knobs[def.key] ?? def.default;
          const isSlider = def.widget === "slider";
          const inputId = `setting-${def.key}`;
          const helpId = `setting-help-${def.key}`;
          return (
            <div key={def.key} className="kern-settings-field">
              <label htmlFor={inputId}>{def.label}</label>
              <p id={helpId} className="kern-settings-help">
                {def.help}
              </p>
              <input
                id={inputId}
                className="kern-settings-input"
                type={isSlider ? "range" : "number"}
                min={def.min_value}
                max={def.max_value}
                step={def.step}
                value={current}
                aria-describedby={helpId}
                onChange={(event) => {
                  const raw = event.target.value;
                  if (raw === "") {
                    return;
                  }
                  const value = Number(raw);
                  if (!Number.isFinite(value)) {
                    return;
                  }
                  const next = {
                    ...knobs,
                    [def.key]: clampSetting(def, value),
                  };
                  setKnobs(next);
                  persistKnobs(next, authUserKey);
                }}
              />
              {isSlider ? (
                <span className="kern-settings-help" aria-hidden="true">
                  {current}
                </span>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}
