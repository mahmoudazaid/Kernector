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
  status: "active",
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
  status: "active",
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
  enabled: true,
  updated_at: "2020-01-01T00:00:00+00:00",
};

const EMBED_MODEL: ProviderModel = {
  provider: "openrouter",
  model_id: "openai/text-embedding-3-small",
  display_name: "text embedding 3 small",
  via_label: "via OpenRouter",
  supports_chat: false,
  supports_embedding: true,
  enabled: true,
  updated_at: "2020-01-01T00:00:00+00:00",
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
      screen.queryByRole("button", { name: "Add" }),
    ).not.toBeInTheDocument();
  });

  it("empty state contains only Add and no preselected provider", async () => {
    asAdmin();
    render(<AiProvidersPanel apiBaseUrl="" listProviders={async () => []} />);
    expect(
      await screen.findByRole("heading", { name: "AI Providers" }),
    ).toBeInTheDocument();
    expect(screen.getByText("No AI providers configured")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add" })).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(
      screen.queryByText(/OpenRouter credential: missing/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Save System AI configuration/i }),
    ).not.toBeInTheDocument();
  });

  it("renders OpenRouter and Ollama cards with name, status, and Active models only", async () => {
    asAdmin();
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER, OLLAMA]}
      />,
    );
    expect(await screen.findByText("OpenRouter")).toBeInTheDocument();
    expect(screen.getByText("Ollama")).toBeInTheDocument();
    expect(screen.getAllByText("Active")).toHaveLength(2);
    expect(document.querySelectorAll(".kern-provider-logo")).toHaveLength(2);
    expect(
      document.querySelector('img[src="/brand/providers/ollama.png"]'),
    ).toBeTruthy();
    expect(
      document.querySelector('img[src="/brand/providers/openrouter.svg"]'),
    ).toBeTruthy();
    expect(screen.getAllByText("Active models")).toHaveLength(2);
    expect(screen.queryByText("Base URL")).not.toBeInTheDocument();
    expect(screen.queryByText("Request timeout")).not.toBeInTheDocument();
    expect(screen.queryByText("API key hint")).not.toBeInTheDocument();
    expect(screen.queryByText("…cret")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Rotate key" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue(/sk-/i)).not.toBeInTheDocument();
  });

  it("Add OpenRouter flow has write-only key; Ollama form has no API key or timeouts", async () => {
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
    await user.click(await screen.findByRole("button", { name: "Add" }));
    expect(
      await screen.findByRole("heading", { name: "Add provider" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "OpenRouter" }));
    const key = screen.getByLabelText("API key");
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    expect(
      screen.queryByLabelText(/Request timeout/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Probe timeout/i)).not.toBeInTheDocument();
    await user.type(key, "sk-test-secret-value");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveOpenRouter).toHaveBeenCalled());
    expect(saveOpenRouter.mock.calls[0][1]).toEqual({
      base_url: "https://openrouter.ai/api/v1",
      api_key: "sk-test-secret-value",
    });
    expect(saveOpenRouter.mock.calls[0][1]).not.toHaveProperty(
      "request_timeout",
    );
    expect(JSON.stringify(localStorage)).not.toContain("sk-test-secret-value");
    expect(JSON.stringify(sessionStorage)).not.toContain("sk-test-secret-value");

    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.click(screen.getByRole("button", { name: /^Ollama/ }));
    expect(screen.queryByLabelText("API key")).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText(/Request timeout/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Probe timeout/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveOllama).toHaveBeenCalled());
    expect(saveOllama.mock.calls[0][1]).toEqual({
      base_url: "http://localhost:11434",
    });
    expect(saveOllama.mock.calls[0][1]).not.toHaveProperty("request_timeout");
    expect(saveOllama.mock.calls[0][1]).not.toHaveProperty("probe_timeout");
  });

  it("Manage models drafts locally until Save and Close; Close confirms when dirty", async () => {
    const user = userEvent.setup();
    asAdmin();
    const listModels = vi.fn().mockResolvedValue([CHAT_MODEL]);
    const addModel = vi.fn().mockResolvedValue({
      ...EMBED_MODEL,
      model_id: "anthropic/claude-sonnet-4.5",
      display_name: "Claude Sonnet 4.5",
      supports_chat: true,
      supports_embedding: false,
    });
    const removeModel = vi.fn().mockResolvedValue(undefined);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={listModels}
        addModel={addModel}
        removeModel={removeModel}
      />,
    );
    await user.click(
      await screen.findByRole("button", { name: "Manage models" }),
    );
    expect(await screen.findByText(/Model ID:/i)).toBeInTheDocument();
    expect(screen.queryByText("via OpenRouter")).not.toBeInTheDocument();
    expect(
      document.querySelector(".kern-model-list .kern-badge"),
    ).toHaveTextContent("Chat");
    expect(screen.getByLabelText("Add model ID")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Save and Close" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Remove from Active models/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Remove GPT-4o mini" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Remove GPT-4o mini" }));
    expect(removeModel).not.toHaveBeenCalled();
    expect(screen.queryByText("GPT-4o mini")).not.toBeInTheDocument();

    await user.type(
      screen.getByLabelText("Add model ID"),
      "anthropic/claude-sonnet-4.5",
    );
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(addModel).not.toHaveBeenCalled();
    expect(screen.getByText("claude sonnet 4.5")).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(
      await screen.findByRole("heading", { name: "Discard unsaved changes?" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(
      screen.getByRole("heading", { name: /Manage models — OpenRouter/i }),
    ).toBeInTheDocument();

    await user.click(
      within(dialog).getByRole("button", { name: "Save and Close" }),
    );
    await waitFor(() => expect(removeModel).toHaveBeenCalled());
    expect(addModel).toHaveBeenCalledWith(
      expect.any(String),
      "openrouter",
      expect.objectContaining({
        model_id: "anthropic/claude-sonnet-4.5",
      }),
      expect.anything(),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("heading", { name: /Manage models — OpenRouter/i }),
      ).not.toBeInTheDocument(),
    );
  });

  it("Manage models Close dismisses immediately when there are no changes", async () => {
    const user = userEvent.setup();
    asAdmin();
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={async () => [CHAT_MODEL]}
      />,
    );
    await user.click(
      await screen.findByRole("button", { name: "Manage models" }),
    );
    expect(
      await screen.findByRole("heading", { name: /Manage models — OpenRouter/i }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(
      screen.queryByRole("heading", { name: "Discard unsaved changes?" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: /Manage models — OpenRouter/i }),
    ).not.toBeInTheDocument();
  });

  it("Edit connection replaces OpenRouter API key without a Rotate key action", async () => {
    const user = userEvent.setup();
    asAdmin();
    const saveOpenRouter = vi.fn().mockResolvedValue(OPENROUTER);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        saveOpenRouter={saveOpenRouter}
      />,
    );
    expect(
      screen.queryByRole("button", { name: "Rotate key" }),
    ).not.toBeInTheDocument();
    await user.click(
      await screen.findByRole("button", { name: "Edit connection" }),
    );
    expect(
      await screen.findByRole("heading", {
        name: "Edit OpenRouter connection",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Leave blank to keep the current key/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByLabelText(/Request timeout/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Probe timeout/i)).not.toBeInTheDocument();
    const key = screen.getByLabelText("API key");
    await user.type(key, "sk-rotated-secret");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveOpenRouter).toHaveBeenCalled());
    expect(saveOpenRouter.mock.calls[0][1].api_key).toBe("sk-rotated-secret");
    expect(saveOpenRouter.mock.calls[0][1]).not.toHaveProperty(
      "request_timeout",
    );
  });

  it("shows Enable for disabled providers and restores them", async () => {
    const user = userEvent.setup();
    asAdmin();
    const disabledCard: ProviderCard = { ...OPENROUTER, status: "disabled" };
    const enableProvider = vi.fn().mockResolvedValue(OPENROUTER);
    const listProviders = vi
      .fn()
      .mockResolvedValueOnce([disabledCard])
      .mockResolvedValueOnce([OPENROUTER]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={listProviders}
        enableProvider={enableProvider}
      />,
    );
    expect(await screen.findByText("Disabled")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Disable" }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Enable" }));
    await waitFor(() => expect(enableProvider).toHaveBeenCalled());
    expect(await screen.findByText("Active")).toBeInTheDocument();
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
