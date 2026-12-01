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
  capability_status: "verified",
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
  capability_status: "verified",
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
    expect(screen.getByRole("switch", { name: "OpenRouter active" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(screen.getByRole("switch", { name: "Ollama active" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(document.querySelectorAll(".kern-provider-logo")).toHaveLength(0);
    expect(
      document.querySelector('img[src="/brand/providers/ollama.png"]'),
    ).toBeNull();
    expect(
      document.querySelector('img[src="/brand/providers/openrouter.svg"]'),
    ).toBeNull();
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
      display_name: "OpenRouter",
      base_url: null,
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
      display_name: "Ollama",
      base_url: "http://localhost:11434",
    });
    expect(saveOllama.mock.calls[0][1]).not.toHaveProperty("request_timeout");
    expect(saveOllama.mock.calls[0][1]).not.toHaveProperty("probe_timeout");
  });

  it("Edit drafts models locally until Save and Close; Close confirms when dirty", async () => {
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
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    expect(
      await screen.findByRole("heading", { name: "Edit OpenRouter" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Connection")).toBeInTheDocument();
    expect(screen.getByText("Models")).toBeInTheDocument();
    expect(await screen.findByText(/Model ID:/i)).toBeInTheDocument();
    expect(screen.queryByText("via OpenRouter")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Chat")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Embedding")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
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
      screen.getByRole("heading", { name: "Edit OpenRouter" }),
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
    expect(addModel.mock.calls[0][2]).not.toHaveProperty("supports_chat");
    expect(addModel.mock.calls[0][2]).not.toHaveProperty("supports_embedding");
    await waitFor(() =>
      expect(
        screen.queryByRole("heading", { name: "Edit OpenRouter" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("hides disabled catalog rows and allowlists them via Add without treating as already allowed", async () => {
    const user = userEvent.setup();
    asAdmin();
    const discoveredChat: ProviderModel = {
      ...CHAT_MODEL,
      enabled: false,
    };
    const discoveredEmbed: ProviderModel = {
      ...EMBED_MODEL,
      enabled: false,
    };
    const listModels = vi
      .fn()
      .mockResolvedValue([discoveredChat, discoveredEmbed]);
    const addModel = vi.fn().mockImplementation(
      async (_csrf: string, _provider: string, body: { model_id: string }) => {
        if (body.model_id === discoveredEmbed.model_id) {
          return { ...discoveredEmbed, enabled: true };
        }
        return { ...discoveredChat, enabled: true };
      },
    );
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={listModels}
        addModel={addModel}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    expect(
      await screen.findByRole("heading", { name: "Edit OpenRouter" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("GPT-4o mini")).not.toBeInTheDocument();
    expect(screen.queryByText(/text embedding 3 small/i)).not.toBeInTheDocument();

    await user.type(
      screen.getByLabelText("Add model ID"),
      discoveredEmbed.model_id,
    );
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(
      screen.queryByText("Model already allowed."),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/text embedding 3 small/i)).toBeInTheDocument();
    expect(document.querySelector(".kern-model-list .kern-badge")).toHaveTextContent(
      "Embedding",
    );

    await user.click(
      within(dialog).getByRole("button", { name: "Save and Close" }),
    );
    await waitFor(() => expect(addModel).toHaveBeenCalled());
    expect(addModel).toHaveBeenCalledWith(
      expect.any(String),
      "openrouter",
      expect.objectContaining({ model_id: discoveredEmbed.model_id }),
      expect.anything(),
    );
  });

  it("Edit Close dismisses immediately when there are no changes", async () => {
    const user = userEvent.setup();
    asAdmin();
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={async () => [CHAT_MODEL]}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    expect(
      await screen.findByRole("heading", { name: "Edit OpenRouter" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(
      screen.queryByRole("heading", { name: "Discard unsaved changes?" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Edit OpenRouter" }),
    ).not.toBeInTheDocument();
  });

  it("Edit shows masked API key and replaces it after in-field edit icon", async () => {
    const user = userEvent.setup();
    asAdmin();
    const saveOpenRouter = vi.fn().mockResolvedValue(OPENROUTER);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={async () => []}
        saveOpenRouter={saveOpenRouter}
      />,
    );
    expect(
      screen.queryByRole("button", { name: "Rotate key" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Edit connection" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Manage models" }),
    ).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    expect(
      await screen.findByRole("heading", { name: "Edit OpenRouter" }),
    ).toBeInTheDocument();
    expect(screen.getByText("****************")).toBeInTheDocument();
    expect(
      screen.getByText(/Stored write-only\. Never shown in full/i),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("API key")).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText(/Request timeout/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Probe timeout/i)).not.toBeInTheDocument();
    const displayName = screen.getByLabelText("Display name");
    expect(displayName).not.toHaveAttribute("readonly");
    await user.clear(displayName);
    await user.type(displayName, "Company OpenRouter");
    await user.click(screen.getByRole("button", { name: "Replace API key" }));
    expect(
      screen.getByText(/Paste the new key, then confirm with the save icon/i),
    ).toBeInTheDocument();
    const key = screen.getByLabelText("API key");
    expect(key.className).toContain("kern-credential-mask-input");
    await user.type(key, "sk-rotated-secret");
    expect(
      screen.getByRole("button", { name: "Cancel API key replace" }),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Confirm new API key" }),
    );
    expect(screen.getByText("****************")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Replace API key" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save and Close" }));
    await waitFor(() => expect(saveOpenRouter).toHaveBeenCalled());
    expect(saveOpenRouter.mock.calls[0][1].api_key).toBe("sk-rotated-secret");
    expect(saveOpenRouter.mock.calls[0][1].display_name).toBe(
      "Company OpenRouter",
    );
    expect(saveOpenRouter.mock.calls[0][1]).not.toHaveProperty(
      "request_timeout",
    );
  });

  it("Edit Ollama allows changing display name", async () => {
    const user = userEvent.setup();
    asAdmin();
    const saveOllama = vi.fn().mockResolvedValue({
      ...OLLAMA,
      display_name: "Local Ollama",
    });
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OLLAMA]}
        listModels={async () => []}
        saveOllama={saveOllama}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    expect(
      await screen.findByRole("heading", { name: "Edit Ollama" }),
    ).toBeInTheDocument();
    const displayName = screen.getByLabelText("Display name");
    expect(displayName).toHaveValue("Ollama");
    expect(displayName).not.toHaveAttribute("readonly");
    await user.clear(displayName);
    await user.type(displayName, "Local Ollama");
    await user.click(screen.getByRole("button", { name: "Save and Close" }));
    await waitFor(() => expect(saveOllama).toHaveBeenCalled());
    expect(saveOllama.mock.calls[0][1]).toEqual({
      display_name: "Local Ollama",
      base_url: "http://localhost:11434",
    });
  });

  it("shows Inactive switch for disabled providers and restores them", async () => {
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
    const toggle = await screen.findByRole("switch", {
      name: "OpenRouter active",
    });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(
      screen.queryByRole("button", { name: "Disable" }),
    ).not.toBeInTheDocument();
    await user.click(toggle);
    await waitFor(() => expect(enableProvider).toHaveBeenCalled());
    expect(
      await screen.findByRole("switch", { name: "OpenRouter active" }),
    ).toHaveAttribute("aria-checked", "true");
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
    await user.click(
      await screen.findByRole("switch", { name: "OpenRouter active" }),
    );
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

  it("offers one chat and one embedding selector from eligible models only", async () => {
    asAdmin();
    const disabled: ProviderCard = { ...OLLAMA, status: "disabled" };
    const listEligibleModels = vi
      .fn()
      .mockImplementation(
        async (provider: string, purpose: "chat" | "embedding") => {
          if (provider !== "openrouter") {
            return [];
          }
          if (purpose === "chat") {
            return [CHAT_MODEL];
          }
          return [EMBED_MODEL];
        },
      );
    render(
      <AiDefaultsPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER, disabled]}
        listEligibleModels={listEligibleModels}
        loadDefaults={async () => DEFAULTS}
        saveDefaults={vi.fn()}
      />,
    );
    const chatDefault = await screen.findByLabelText("Chat default");
    const embeddingDefault = screen.getByLabelText("Embedding default");
    expect(
      screen.queryByLabelText("Chat provider"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText("Embedding provider"),
    ).not.toBeInTheDocument();

    await waitFor(() => expect(listEligibleModels).toHaveBeenCalled());
    expect(listEligibleModels).toHaveBeenCalledWith(
      "openrouter",
      "chat",
      expect.objectContaining({ baseUrl: "" }),
    );
    expect(listEligibleModels).toHaveBeenCalledWith(
      "openrouter",
      "embedding",
      expect.objectContaining({ baseUrl: "" }),
    );
    await waitFor(() => {
      expect(
        within(chatDefault).getByRole("option", {
          name: "OpenRouter — openai/gpt-4o-mini",
        }),
      ).toBeInTheDocument();
    });
    expect(
      within(chatDefault).queryByRole("option", {
        name: /text-embedding-3-small/i,
      }),
    ).not.toBeInTheDocument();
    expect(
      within(chatDefault).queryByRole("option", {
        name: /unknown-manual-model/i,
      }),
    ).not.toBeInTheDocument();

    expect(
      within(embeddingDefault).getByRole("option", {
        name: "OpenRouter — openai/text-embedding-3-small",
      }),
    ).toBeInTheDocument();
    expect(
      within(embeddingDefault).queryByRole("option", {
        name: /gpt-4o-mini/i,
      }),
    ).not.toBeInTheDocument();
    expect(
      within(embeddingDefault).queryByRole("option", {
        name: /unknown-manual-model/i,
      }),
    ).not.toBeInTheDocument();
    expect(
      within(embeddingDefault).queryByRole("option", { name: /Ollama/i }),
    ).not.toBeInTheDocument();
  });
});
