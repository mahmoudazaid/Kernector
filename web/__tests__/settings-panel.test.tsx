import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPanel } from "@/components/settings/SettingsPanel";
import type { RuntimeSettingsResponse } from "@/lib/api/settings";
import {
  loadRuntimeSettings,
  RUNTIME_SETTINGS_STORAGE_KEY,
} from "@/lib/settings/runtime-settings-storage";
import {
  ACTIVE_SESSION_STORAGE_KEY,
  loadActiveSession,
  setActiveConversationId,
} from "@/lib/session/active-session";
import {
  CONVERSATIONS_STORAGE_KEY,
  createConversation,
  getConversation,
} from "@/lib/session/conversations";
import { clearAuthSession } from "@/lib/auth/session-store";

const CATALOG: RuntimeSettingsResponse = {
  providers: ["openrouter", "ollama"],
  default_provider: "openrouter",
  openrouter: {
    models: ["openai/gpt-4o-mini", "anthropic/claude-3.5"],
    default_model: "openai/gpt-4o-mini",
  },
  ollama: {
    default_base_url: "http://127.0.0.1:11434",
    default_model: "llama3.2",
  },
  model_settings: [
    {
      key: "temperature",
      label: "Temperature",
      widget: "slider",
      default: 0.3,
      min_value: 0,
      max_value: 2,
      step: 0.1,
      help: "Higher is more creative.",
      providers: ["openrouter", "ollama"],
    },
    {
      key: "max_tokens",
      label: "Max Tokens",
      widget: "number",
      default: 1000,
      min_value: 100,
      max_value: 10000,
      step: 100,
      help: "Upper bound on reply length.",
      providers: ["openrouter", "ollama"],
    },
    {
      key: "top_p",
      label: "Top P",
      widget: "slider",
      default: 1,
      min_value: 0,
      max_value: 1,
      step: 0.1,
      help: "Nucleus sampling.",
      providers: ["openrouter", "ollama"],
    },
  ],
  enabled_packs: ["software-delivery"],
  short_term_memory_enabled: false,
  constraints: {
    max_input_length: 10000,
    max_upload_bytes: 5242880,
    supported_upload_suffixes: [".markdown", ".md", ".pdf", ".txt"],
  },
};

describe("SettingsPanel", () => {
  beforeEach(() => {
    localStorage.clear();
    clearAuthSession();
  });

  it("shows the brand loader while the catalog is loading", () => {
    render(
      <SettingsPanel
        apiBaseUrl="http://127.0.0.1:8000"
        loadCatalog={() => new Promise(() => {})}
      />,
    );

    expect(
      screen.queryByRole("heading", { name: "Generation parameters" }),
    ).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(/loading settings/i);
  });

  it("renders knobs only and points admins to AI Providers / Defaults", async () => {
    render(
      <SettingsPanel
        apiBaseUrl="http://127.0.0.1:8000"
        loadCatalog={async () => CATALOG}
      />,
    );

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Generation parameters",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/AI Providers/i)).toBeInTheDocument();
    expect(screen.getByText(/AI Defaults/i)).toBeInTheDocument();

    expect(screen.queryByRole("radio", { name: /OpenRouter/i })).toBeNull();
    expect(screen.queryByRole("radio", { name: /Ollama/i })).toBeNull();
    expect(screen.queryByLabelText(/Ollama base URL/i)).toBeNull();
    expect(screen.queryByLabelText(/OpenRouter model/i)).toBeNull();
    expect(screen.queryByLabelText(/^Ollama model$/i)).toBeNull();

    expect(screen.getByLabelText(/Temperature/i)).toHaveValue("0.3");
    expect(screen.getByLabelText(/Max Tokens/i)).toHaveValue(1000);
    expect(screen.getByLabelText(/Top P/i)).toHaveValue("1");
  });

  it("persists the three knobs and ignores stale provider/model in localStorage", async () => {
    localStorage.setItem(
      RUNTIME_SETTINGS_STORAGE_KEY,
      JSON.stringify({
        provider: "ollama",
        model: "stale-model",
        settings: { temperature: 0.7, max_tokens: 500, top_p: 0.5 },
      }),
    );

    render(
      <SettingsPanel
        apiBaseUrl="http://127.0.0.1:8000"
        loadCatalog={async () => CATALOG}
      />,
    );

    expect(await screen.findByLabelText(/^Temperature$/i)).toHaveValue("0.7");
    expect(screen.getByLabelText(/^Max Tokens$/i)).toHaveValue(500);
    expect(screen.getByLabelText(/^Top P$/i)).toHaveValue("0.5");
    expect(screen.queryByRole("radio", { name: /Ollama/i })).toBeNull();
    expect(screen.queryByDisplayValue("stale-model")).toBeNull();

    await waitFor(() => {
      const stored = loadRuntimeSettings();
      expect(stored?.settings).toEqual({
        temperature: 0.7,
        max_tokens: 500,
        top_p: 0.5,
      });
    });
  });

  it("clamps out-of-range stored settings on hydrate", async () => {
    localStorage.setItem(
      RUNTIME_SETTINGS_STORAGE_KEY,
      JSON.stringify({
        provider: "openrouter",
        model: "openai/gpt-4o-mini",
        settings: { temperature: 99, max_tokens: -5, top_p: 1 },
      }),
    );

    render(
      <SettingsPanel
        apiBaseUrl="http://127.0.0.1:8000"
        loadCatalog={async () => CATALOG}
      />,
    );

    expect(await screen.findByLabelText(/^Temperature$/i)).toHaveValue("2");
    expect(screen.getByLabelText(/^Max Tokens$/i)).toHaveValue(100);
    await waitFor(() => {
      expect(loadRuntimeSettings()?.settings).toEqual({
        temperature: 2,
        max_tokens: 100,
        top_p: 1,
      });
    });
  });

  it("clamps model settings and ignores empty clears", async () => {
    const user = userEvent.setup();
    render(
      <SettingsPanel
        apiBaseUrl="http://127.0.0.1:8000"
        loadCatalog={async () => CATALOG}
      />,
    );

    const maxTokens = await screen.findByLabelText(/Max Tokens/i);
    await user.clear(maxTokens);
    await waitFor(() => {
      expect(loadRuntimeSettings()?.settings.max_tokens).toBe(1000);
    });

    await user.clear(maxTokens);
    await user.type(maxTokens, "99999");
    await waitFor(() => {
      expect(loadRuntimeSettings()?.settings.max_tokens).toBe(10000);
    });
  });

  it("shows a safe error when the catalog fails", async () => {
    const user = userEvent.setup();
    const loadCatalog = vi
      .fn()
      .mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValueOnce(CATALOG);

    render(
      <SettingsPanel
        apiBaseUrl="http://127.0.0.1:8000"
        loadCatalog={loadCatalog}
      />,
    );

    expect(
      await screen.findByText(/Settings catalog unavailable/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/boom|Traceback/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Retry$/i }));

    expect(
      await screen.findByLabelText(/Temperature/i),
    ).toBeInTheDocument();
    expect(loadCatalog).toHaveBeenCalledTimes(2);
  });

  it("leaves conversation storage untouched when knobs change", async () => {
    const user = userEvent.setup();
    const created = createConversation({
      title: "keep this turn",
      messages: [{ id: "1", role: "user", content: "keep this turn" }],
      draft: "keep this draft",
    });
    setActiveConversationId(created.id);
    const sessionBefore = localStorage.getItem(ACTIVE_SESSION_STORAGE_KEY);
    const conversationsBefore = localStorage.getItem(CONVERSATIONS_STORAGE_KEY);

    render(
      <SettingsPanel
        apiBaseUrl="http://127.0.0.1:8000"
        loadCatalog={async () => CATALOG}
      />,
    );

    const maxTokens = await screen.findByLabelText(/^Max Tokens$/i);
    await user.clear(maxTokens);
    await user.type(maxTokens, "1500");

    await waitFor(() => {
      // Digits may accumulate while typing; assert a persisted finite knob.
      const stored = loadRuntimeSettings()?.settings.max_tokens;
      expect(typeof stored).toBe("number");
      expect(stored).toBeGreaterThanOrEqual(100);
      expect(stored).toBeLessThanOrEqual(10000);
    });

    expect(localStorage.getItem(ACTIVE_SESSION_STORAGE_KEY)).toBe(
      sessionBefore,
    );
    expect(localStorage.getItem(CONVERSATIONS_STORAGE_KEY)).toBe(
      conversationsBefore,
    );
    expect(loadActiveSession()).toEqual({ activeConversationId: created.id });
    expect(getConversation(created.id)).toMatchObject({
      draft: "keep this draft",
      messages: [{ id: "1", role: "user", content: "keep this turn" }],
    });
  });
});
