import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AiProvidersPanel } from "@/components/settings/AiProvidersPanel";
import { AiDefaultsPanel } from "@/components/settings/AiDefaultsPanel";
import { SettingsSubnav } from "@/components/settings/SettingsSubnav";
import type {
  ProviderCard,
  ProviderModel,
  SystemAiDefaults,
} from "@/lib/api/system-ai-providers";
import { clearAuthSession, setAuthSession } from "@/lib/auth/session-store";
import { NAV_ITEMS } from "@/lib/navigation";

vi.mock("next/navigation", () => ({
  usePathname: () => "/settings/providers",
}));

const OPENROUTER: ProviderCard = {
  provider: "openrouter",
  display_name: "OpenRouter",
  status: "configured",
  base_url: "https://openrouter.ai/api/v1",
  request_timeout: 60,
  probe_timeout: null,
  credential_key_hint: "cret",
  credential_status: "active",
  allowed_model_count: 1,
  supports_embeddings: true,
};

const OLLAMA: ProviderCard = {
  provider: "ollama",
  display_name: "Ollama",
  status: "configured",
  base_url: "http://localhost:11434",
  request_timeout: 30,
  probe_timeout: 5,
  credential_key_hint: null,
  credential_status: null,
  allowed_model_count: 0,
  supports_embeddings: false,
};

const CHAT_MODEL: ProviderModel = {
  provider: "openrouter",
  model_id: "openai/gpt-4o-mini",
  display_name: "GPT-4o mini",
  via_label: "via OpenRouter",
  supports_chat: true,
  supports_embedding: false,
};

const EMBED_MODEL: ProviderModel = {
  provider: "openrouter",
  model_id: "openai/text-embedding-3-small",
  display_name: "text embedding 3 small",
  via_label: "via OpenRouter",
  supports_chat: false,
  supports_embedding: true,
};

const DEFAULTS: SystemAiDefaults = {
  chat_provider: null,
  chat_model: null,
  embedding_provider: null,
  embedding_model: null,
  rewrite_note: "Uses the Chat provider and model in v1",
  judge_note: "Not available in v1",
  embedding_reindex_note:
    "Changing the embedding model can require reindexing all Workspaces.",
};

function asAdmin(): void {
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
}

describe("AI Providers UX", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    clearAuthSession();
  });

  it("hides provider management without system.settings.manage", async () => {
    setAuthSession({
      user: { user_id: "usr_1", username: "member", permissions: [] },
      csrfToken: "csrf",
      preferencesStatus: "ready",
      preferences: null,
    });
    render(<AiProvidersPanel apiBaseUrl="" listProviders={async () => []} />);
    expect(
      await screen.findByText(/System administrator access is required/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Add provider" }),
    ).not.toBeInTheDocument();
  });

  it("empty state contains only Add provider and no preselected provider", async () => {
    asAdmin();
    render(<AiProvidersPanel apiBaseUrl="" listProviders={async () => []} />);
    expect(
      await screen.findByRole("heading", { name: "AI Providers" }),
    ).toBeInTheDocument();
    expect(screen.getByText("No AI providers configured")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Add provider" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(
      screen.queryByText(/OpenRouter credential: missing/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Save System AI configuration/i }),
    ).not.toBeInTheDocument();
  });

  it("renders OpenRouter and Ollama cards together with metadata-only status", async () => {
    asAdmin();
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER, OLLAMA]}
      />,
    );
    expect(await screen.findByText("OpenRouter")).toBeInTheDocument();
    expect(screen.getByText("Ollama")).toBeInTheDocument();
    expect(screen.getAllByText(/Status: Configured/i)).toHaveLength(2);
    expect(screen.getByText("…cret")).toBeInTheDocument();
    expect(screen.queryByDisplayValue(/sk-/i)).not.toBeInTheDocument();
  });

  it("Add OpenRouter flow has write-only key; Ollama form has no API key", async () => {
    const user = userEvent.setup();
    asAdmin();
    const saveOpenRouter = vi.fn().mockResolvedValue(OPENROUTER);
    const saveOllama = vi.fn().mockResolvedValue(OLLAMA);
    const listProviders = vi
      .fn()
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([OPENROUTER])
      .mockResolvedValueOnce([OPENROUTER, OLLAMA]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={listProviders}
        saveOpenRouter={saveOpenRouter}
        saveOllama={saveOllama}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Add provider" }));
    expect(
      await screen.findByRole("heading", { name: "Add provider" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "OpenRouter" }));
    const key = screen.getByLabelText("API key");
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    await user.type(key, "sk-test-secret-value");
    await user.click(screen.getByRole("button", { name: "Save provider" }));
    await waitFor(() => expect(saveOpenRouter).toHaveBeenCalled());
    expect(saveOpenRouter.mock.calls[0][1].api_key).toBe("sk-test-secret-value");
    expect(JSON.stringify(localStorage)).not.toContain("sk-test-secret-value");
    expect(JSON.stringify(sessionStorage)).not.toContain("sk-test-secret-value");

    await user.click(screen.getByRole("button", { name: "Add provider" }));
    await user.click(screen.getByRole("button", { name: /^Ollama/ }));
    expect(screen.queryByLabelText("API key")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save provider" }));
    await waitFor(() => expect(saveOllama).toHaveBeenCalled());
  });

  it("Manage models shows via OpenRouter rows and no comma-separated field", async () => {
    const user = userEvent.setup();
    asAdmin();
    const listModels = vi
      .fn()
      .mockResolvedValueOnce([CHAT_MODEL])
      .mockResolvedValue([CHAT_MODEL, EMBED_MODEL]);
    const addModel = vi.fn().mockResolvedValue({
      ...EMBED_MODEL,
      model_id: "anthropic/claude-sonnet-4.5",
      display_name: "Claude Sonnet 4.5",
      supports_chat: true,
      supports_embedding: false,
    });
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={listModels}
        addModel={addModel}
      />,
    );
    await user.click(
      await screen.findByRole("button", { name: "Manage models" }),
    );
    expect(
      await screen.findByText("via OpenRouter"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Model ID:/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Add model ID")).toBeInTheDocument();
    expect(
      screen.queryByLabelText(/Allowed chat models/i),
    ).not.toBeInTheDocument();
    await user.type(
      screen.getByLabelText("Add model ID"),
      "anthropic/claude-sonnet-4.5",
    );
    await user.click(screen.getByRole("button", { name: "Add model" }));
    await waitFor(() => expect(addModel).toHaveBeenCalled());
  });

  it("disable confirmation surfaces defaults usage errors", async () => {
    const user = userEvent.setup();
    asAdmin();
    const { ApiError } = await import("@/lib/api/errors");
    const disableProvider = vi.fn().mockRejectedValue(
      new ApiError({
        status: 422,
        title: "HTTP error",
        detail:
          "provider is used by AI defaults; change defaults before disabling",
        code: "http_422",
      }),
    );
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        disableProvider={disableProvider}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Disable" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Disable" }));
    expect(
      await screen.findByText(/change defaults before disabling/i),
    ).toBeInTheDocument();
  });

  it("keeps Settings as the only top-level AI nav item", () => {
    expect(NAV_ITEMS.filter((item) => item.href.startsWith("/settings"))).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ label: "Settings", href: "/settings" }),
      ]),
    );
    expect(
      NAV_ITEMS.some(
        (item) =>
          item.label === "AI Providers" || item.href === "/settings/ai",
      ),
    ).toBe(false);
  });

  it("shows internal Settings subnav for admins", async () => {
    asAdmin();
    render(<SettingsSubnav />);
    expect(
      screen.getByRole("link", { name: "AI Providers" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "AI Defaults" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Generation parameters" }),
    ).toBeInTheDocument();
  });
});

describe("AI Defaults UX", () => {
  beforeEach(() => {
    clearAuthSession();
  });

  it("filters chat models by selected provider and hides disabled providers", async () => {
    const user = userEvent.setup();
    asAdmin();
    const disabled: ProviderCard = { ...OLLAMA, status: "disabled" };
    const listModels = vi.fn().mockImplementation(async (provider: string) => {
      if (provider === "openrouter") {
        return [CHAT_MODEL, EMBED_MODEL];
      }
      return [];
    });
    render(
      <AiDefaultsPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER, disabled]}
        listModels={listModels}
        loadDefaults={async () => DEFAULTS}
        saveDefaults={vi.fn()}
      />,
    );
    const chatProvider = await screen.findByLabelText("Chat provider");
    const options = within(chatProvider).getAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual([
      "Select a provider",
      "OpenRouter",
    ]);
    await user.selectOptions(chatProvider, "openrouter");
    await waitFor(() =>
      expect(listModels).toHaveBeenCalledWith("openrouter", expect.anything()),
    );
    const chatModel = screen.getByLabelText("Chat model");
    await waitFor(() => {
      expect(
        within(chatModel).getByRole("option", {
          name: /GPT-4o mini — via OpenRouter/i,
        }),
      ).toBeInTheDocument();
    });
    expect(
      within(chatModel).queryByRole("option", { name: /text embedding/i }),
    ).not.toBeInTheDocument();

    const embeddingProvider = screen.getByLabelText("Embedding provider");
    expect(
      within(embeddingProvider).queryByRole("option", { name: "Ollama" }),
    ).not.toBeInTheDocument();
  });
});
