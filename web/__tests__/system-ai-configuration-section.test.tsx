import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPanel } from "@/components/settings/SettingsPanel";
import { SystemAiConfigurationSection } from "@/components/settings/SystemAiConfigurationSection";
import type { RuntimeSettingsResponse } from "@/lib/api/settings";
import type { SystemAiSettingsResponse } from "@/lib/api/system-ai";
import { clearAuthSession, setAuthSession } from "@/lib/auth/session-store";
import { NAV_ITEMS } from "@/lib/navigation";

const CATALOG: RuntimeSettingsResponse = {
  providers: ["openrouter", "ollama"],
  default_provider: "openrouter",
  openrouter: {
    models: ["openai/gpt-4o-mini"],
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
  ],
  enabled_packs: [],
  short_term_memory_enabled: false,
  constraints: {
    max_input_length: 10000,
    max_upload_bytes: 5242880,
    supported_upload_suffixes: [".markdown", ".md", ".pdf", ".txt"],
  },
};

const VIEW: SystemAiSettingsResponse = {
  configured: true,
  primary_provider: "openrouter",
  provider_base_url: "https://openrouter.ai/api/v1",
  default_chat_model: "openai/gpt-4o-mini",
  allowed_chat_models: ["openai/gpt-4o-mini"],
  embedding_model: "openai/text-embedding-3-small",
  provider_timeout: 60,
  ollama_base_url: null,
  ollama_default_model: null,
  ollama_timeout: null,
  ollama_probe_timeout: null,
  openrouter_credential_status: "active",
  openrouter_credential_key_hint: "cret",
  purpose_notes: [
    "rewrite inherits chat",
    "embedding uses the selected embedding model",
    "judge is unavailable in v1",
  ],
};

describe("System AI Configuration UI", () => {
  beforeEach(() => {
    localStorage.clear();
    clearAuthSession();
  });

  it("hides System AI section without system.settings.manage", async () => {
    setAuthSession({
      user: { user_id: "usr_1", username: "member", permissions: [] },
      csrfToken: "csrf",
      preferencesStatus: "ready",
      preferences: null,
    });
    render(
      <SettingsPanel
        apiBaseUrl=""
        loadCatalog={async () => CATALOG}
        loadSystemAi={async () => VIEW}
      />,
    );
    await screen.findByRole("heading", { name: "Settings" });
    expect(
      screen.queryByRole("heading", { name: "System AI Configuration" }),
    ).not.toBeInTheDocument();
  });

  it("shows section for system admin and keeps key input empty", async () => {
    setAuthSession({
      user: {
        user_id: "usr_admin",
        username: "admin",
        permissions: ["system.settings.manage"],
      },
      csrfToken: "csrf",
      preferencesStatus: "ready",
      preferences: null,
    });
    const loadSystemAi = vi.fn().mockResolvedValue(VIEW);
    render(
      <SettingsPanel
        apiBaseUrl=""
        loadCatalog={async () => CATALOG}
        loadSystemAi={loadSystemAi}
      />,
    );
    expect(
      await screen.findByRole("heading", { name: "System AI Configuration" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/rewrite inherits chat/i)).toBeInTheDocument();
    expect(screen.getByText(/OpenRouter credential: active/i)).toBeInTheDocument();
    const key = screen.getByLabelText(
      /OpenRouter API key \(also required for embeddings\)/i,
    );
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    expect(JSON.stringify(localStorage)).not.toContain("cret");
    expect(JSON.stringify(localStorage)).not.toMatch(/sk-|api[_-]?key/i);
  });

  it("clears key after successful save and never writes secrets to storage", async () => {
    const user = userEvent.setup();
    const saveSystemAi = vi.fn().mockResolvedValue(VIEW);
    render(
      <SystemAiConfigurationSection
        apiBaseUrl=""
        csrfToken="csrf"
        loadSystemAi={async () => ({
          ...VIEW,
          configured: false,
          openrouter_credential_status: "missing",
          openrouter_credential_key_hint: null,
          default_chat_model: "",
          allowed_chat_models: [],
          embedding_model: "",
        })}
        saveSystemAi={saveSystemAi}
      />,
    );
    await screen.findByRole("heading", { name: "System AI Configuration" });
    await user.type(
      screen.getByLabelText(/OpenRouter API key/i),
      "sk-test-secret-value",
    );
    await user.type(
      screen.getByLabelText(/Default chat model/i),
      "openai/gpt-4o-mini",
    );
    await user.type(
      screen.getByLabelText(/Allowed chat models/i),
      "openai/gpt-4o-mini",
    );
    await user.type(
      screen.getByLabelText(/Embedding model/i),
      "openai/text-embedding-3-small",
    );
    await user.click(
      screen.getByRole("button", { name: /Save System AI configuration/i }),
    );
    await waitFor(() => expect(saveSystemAi).toHaveBeenCalled());
    expect(saveSystemAi.mock.calls[0][1].openrouter_api_key).toBe(
      "sk-test-secret-value",
    );
    expect(screen.getByLabelText(/OpenRouter API key/i)).toHaveValue("");
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it("has no Workspace AI or /settings/ai navigation item", () => {
    expect(
      NAV_ITEMS.some(
        (item) =>
          item.label.toLowerCase().includes("workspace ai") ||
          item.href === "/settings/ai",
      ),
    ).toBe(false);
  });
});
