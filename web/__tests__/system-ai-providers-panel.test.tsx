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
import { formatTimestamp } from "@/lib/format/timestamp";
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
  available_model_count: 1,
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
  available_model_count: 0,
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
  judge_provider: null,
  judge_model: null,
  rewrite_note: "Uses the Chat provider and model in v1",
  judge_note:
    "Optional deployment default Judge. Workflows that request the judge purpose use this Settings selection; rubric and scoring stay with each workflow owner.",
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

  it("renders OpenRouter and Ollama cards with name, status, and Available/Active models", async () => {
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
    expect(screen.getAllByText("Available models")).toHaveLength(2);
    expect(screen.getAllByText("Active models")).toHaveLength(2);
    expect(screen.getAllByText("1")).toHaveLength(2);
    expect(screen.getAllByText("0")).toHaveLength(2);
    const meta = document.querySelector(".kern-provider-meta--split");
    expect(meta).not.toBeNull();
    expect(meta?.firstElementChild?.textContent).toContain("Available models");
    expect(meta?.lastElementChild?.textContent).toContain("Active models");
    expect(screen.queryByText("Base URL")).not.toBeInTheDocument();
    expect(screen.queryByText("Request timeout")).not.toBeInTheDocument();
    expect(screen.queryByText("API key hint")).not.toBeInTheDocument();
    expect(screen.queryByText("…cret")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Rotate key" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue(/sk-/i)).not.toBeInTheDocument();
  });

  it("Add mode uses Connection/Models tabs and enables Models only after connect", async () => {
    const user = userEvent.setup();
    asAdmin();
    const connectProvider = vi.fn().mockResolvedValue(OPENROUTER);
    const listModels = vi.fn().mockResolvedValue([CHAT_MODEL, EMBED_MODEL]);
    const listProviders = vi
      .fn()
      .mockResolvedValueOnce([])
      .mockResolvedValue([OPENROUTER]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={listProviders}
        connectProvider={connectProvider}
        listModels={listModels}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Add" }));
    expect(
      await screen.findByRole("heading", { name: "Add AI connection" }),
    ).toBeInTheDocument();
    const dialog = screen.getByRole("dialog");
    const before = dialog.getBoundingClientRect();
    expect(screen.getByRole("tab", { name: "Connection" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const modelsTab = screen.getByRole("tab", { name: "Models" });
    expect(modelsTab).toBeDisabled();
    expect(
      screen.getByText("Connect first to load available models."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Display name")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Base URL")).toBeInTheDocument();
    const key = screen.getByLabelText("API key");
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    expect(screen.queryByLabelText("Add model ID")).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Request timeout/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Connect" })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Cancel" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Save" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();

    await user.type(
      screen.getByLabelText("Base URL"),
      "https://openrouter.ai/api/v1",
    );
    await user.type(key, "test-api-key-value");
    await user.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(connectProvider).toHaveBeenCalled());
    expect(connectProvider.mock.calls[0][1]).toEqual({
      base_url: "https://openrouter.ai/api/v1",
      api_key: "test-api-key-value",
    });
    expect(JSON.stringify(localStorage)).not.toContain("test-api-key-value");
    expect(JSON.stringify(sessionStorage)).not.toContain("test-api-key-value");

    await waitFor(() =>
      expect(screen.getByRole("tab", { name: "Models" })).toHaveAttribute(
        "aria-selected",
        "true",
      ),
    );
    expect(screen.getByRole("tab", { name: "Models" })).not.toBeDisabled();
    expect(await screen.findByText("GPT-4o mini")).toBeInTheDocument();
    expect(screen.getByText("openai/gpt-4o-mini")).toBeInTheDocument();
    expect(screen.queryByLabelText("Add model ID")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(listModels).toHaveBeenCalled();
    expect(dialog.querySelector(".kern-ai-connection")).not.toHaveAttribute(
      "aria-busy",
    );
    expect(dialog.querySelector(".kern-ai-connection__busy-overlay")).toBeNull();
    const afterConnect = dialog.getBoundingClientRect();
    expect(afterConnect.width).toBe(before.width);
    expect(afterConnect.height).toBe(before.height);
    expect(dialog.querySelector(".kern-ai-connection__header")).not.toBeNull();
    expect(dialog.querySelector(".kern-ai-connection__footer")).toBeNull();
  });

  it("Edit mode exposes both tabs, keeps API key empty, and scrolls long model lists", async () => {
    const user = userEvent.setup();
    asAdmin();
    const updateConnection = vi.fn().mockResolvedValue(OPENROUTER);
    const manyModels = Array.from({ length: 40 }, (_, index) => ({
      ...CHAT_MODEL,
      model_id: `openai/model-${index}`,
      display_name: `Model ${index}`,
    }));
    const listModels = vi.fn().mockResolvedValue(manyModels);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        updateConnection={updateConnection}
        listModels={listModels}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByRole("heading", { name: "OpenRouter" }),
    ).toBeInTheDocument();
    const before = dialog.getBoundingClientRect();
    expect(screen.getByRole("tab", { name: "Connection" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", { name: "Models" })).not.toBeDisabled();
    expect(screen.queryByLabelText("Display name")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Base URL")).toHaveValue(
      "https://openrouter.ai/api/v1",
    );
    expect(screen.getByText("****************")).toBeInTheDocument();
    expect(screen.queryByLabelText("API key")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Replace API key" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Models" }));
    expect(await screen.findByText("Model 0")).toBeInTheDocument();
    const connectionPanel = document.getElementById(
      screen.getByRole("tab", { name: "Connection" }).getAttribute("aria-controls")!,
    );
    const modelsPanel = document.getElementById(
      screen.getByRole("tab", { name: "Models" }).getAttribute("aria-controls")!,
    );
    expect(connectionPanel).toHaveAttribute("hidden");
    expect(modelsPanel).not.toHaveAttribute("hidden");
    expect(screen.queryByRole("button", { name: "Connect" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Search models")).toBeInTheDocument();
    expect(screen.getByText("Filter models")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "All models" }),
    ).toHaveAttribute("aria-pressed", "true");
    expect(
      screen.getByRole("button", { name: "Refresh models" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: "Filter models" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(
        /Model access toggles save immediately/i,
      ),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Cancel" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Save" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Add model ID")).not.toBeInTheDocument();
    const body = dialog.querySelector(".kern-ai-connection__body");
    expect(body).not.toBeNull();
    expect(dialog.className).toContain("kern-dialog-panel--ai-connection");
    expect(
      dialog.querySelectorAll(".kern-ai-connection__model-row"),
    ).toHaveLength(40);
    await user.type(screen.getByLabelText("Search models"), "Model 7");
    expect(screen.getByText("Model 7")).toBeInTheDocument();
    expect(screen.queryByText("Model 0")).not.toBeInTheDocument();
    expect(
      dialog.querySelectorAll(".kern-ai-connection__model-row"),
    ).toHaveLength(1);
    expect(dialog.querySelector(".kern-ai-connection__header")).not.toBeNull();
    expect(dialog.querySelector(".kern-ai-connection__footer")).toBeNull();
    const afterModels = dialog.getBoundingClientRect();
    expect(afterModels.width).toBe(before.width);
    expect(afterModels.height).toBe(before.height);
    expect(dialog.querySelector(".kern-loader")).toBeNull();

    await user.click(screen.getByRole("tab", { name: "Connection" }));
    await user.click(screen.getByRole("button", { name: "Replace API key" }));
    const key = screen.getByLabelText("API key");
    expect(key).toHaveAttribute("type", "password");
    await user.type(key, "test-rotated-key");
    expect(
      screen.getByRole("button", { name: "Cancel API key replace" }),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Confirm new API key" }),
    );
    expect(screen.getByText("****************")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(updateConnection).toHaveBeenCalled());
    expect(updateConnection.mock.calls[0][1]).toBe("openrouter");
    expect(updateConnection.mock.calls[0][2]).toEqual({
      base_url: "https://openrouter.ai/api/v1",
      api_key: "test-rotated-key",
    });
    expect(JSON.stringify(localStorage)).not.toContain("test-rotated-key");
  });

  it("optional API key uses confirm/cancel while typing and never shows a hash until stored", async () => {
    const user = userEvent.setup();
    asAdmin();
    const updateConnection = vi.fn().mockResolvedValue(OLLAMA);
    const listModels = vi.fn().mockResolvedValue([]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OLLAMA]}
        updateConnection={updateConnection}
        listModels={listModels}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByRole("heading", { name: "Ollama" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("****************")).not.toBeInTheDocument();
    const key = screen.getByLabelText("API key");
    expect(key).toHaveValue("");
    expect(
      screen.queryByRole("button", { name: "Confirm new API key" }),
    ).not.toBeInTheDocument();

    await user.type(key, "ollama-optional-secret");
    expect(
      screen.getByRole("button", { name: "Confirm new API key" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Cancel API key replace" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("****************")).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Cancel API key replace" }),
    );
    expect(screen.getByLabelText("API key")).toHaveValue("");
    expect(screen.queryByText("****************")).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("API key"), "ollama-optional-secret");
    await user.click(
      screen.getByRole("button", { name: "Confirm new API key" }),
    );
    expect(screen.queryByText("****************")).not.toBeInTheDocument();
    expect(
      screen.getByText("New key ready. Applied when you click Connect."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Replace API key" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(updateConnection).toHaveBeenCalled());
    expect(updateConnection.mock.calls[0][1]).toBe("ollama");
    expect(updateConnection.mock.calls[0][2]).toEqual({
      base_url: "http://localhost:11434",
      api_key: "ollama-optional-secret",
    });
  });

  it("uses the existing app loader while models are loading", async () => {
    const user = userEvent.setup();
    asAdmin();
    let resolveModels: (value: ProviderModel[]) => void = () => undefined;
    const listModels = vi.fn(
      () =>
        new Promise<ProviderModel[]>((resolve) => {
          resolveModels = resolve;
        }),
    );
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={listModels}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const before = dialog.getBoundingClientRect();
    await user.click(screen.getByRole("tab", { name: "Models" }));
    const connectionRoot = dialog.querySelector(".kern-ai-connection");
    expect(connectionRoot).toHaveAttribute("aria-busy", "true");
    expect(
      dialog.querySelector(".kern-ai-connection__busy-overlay .kern-loader"),
    ).not.toBeNull();
    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Loading models",
    );
    expect(dialog.querySelector(".kern-ai-connection__loader")).toBeNull();
    const during = dialog.getBoundingClientRect();
    expect(during.width).toBe(before.width);
    expect(during.height).toBe(before.height);
    resolveModels([CHAT_MODEL]);
    expect(await screen.findByText("GPT-4o mini")).toBeInTheDocument();
    expect(connectionRoot).not.toHaveAttribute("aria-busy");
    const after = dialog.getBoundingClientRect();
    expect(after.width).toBe(before.width);
    expect(after.height).toBe(before.height);
  });

  it("failed-catalog Retry calls refreshModels for every provider", async () => {
    const user = userEvent.setup();
    asAdmin();
    const unavailable: ProviderCard = {
      ...OLLAMA,
      catalog_refresh_health: "unavailable",
      catalog_refresh_attempted_at: "2026-03-01T00:00:00+00:00",
    };
    const refreshModels = vi.fn().mockResolvedValue({
      ...OLLAMA,
      catalog_refresh_health: "ok",
      catalog_refresh_succeeded_at: "2026-03-01T00:05:00+00:00",
      allowed_model_count: 2,
    });
    const listProviders = vi
      .fn()
      .mockResolvedValueOnce([unavailable])
      .mockResolvedValueOnce([
        {
          ...OLLAMA,
          catalog_refresh_health: "ok",
          allowed_model_count: 2,
        },
      ]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={listProviders}
        refreshModels={refreshModels}
      />,
    );
    expect(
      await screen.findByText(
        "Model catalog refresh failed. Verified models keep last-known-good evidence.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(refreshModels).toHaveBeenCalled());
    expect(refreshModels.mock.calls[0][1]).toBe("ollama");
  });

  it("ignores legacy models_discovery_status when catalog health is ok", async () => {
    asAdmin();
    const legacyPayload = {
      ...OPENROUTER,
      catalog_refresh_health: "ok",
      models_discovery_status: "unavailable",
    } as unknown as ProviderCard;
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={vi.fn().mockResolvedValue([legacyPayload])}
      />,
    );
    expect(await screen.findByText("OpenRouter")).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(
      screen.queryByText("Models could not be loaded"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
  });

  it("Refresh models icon reloads diagnostics and shows sanitized failure for retry", async () => {
    const user = userEvent.setup();
    asAdmin();
    const { ApiError } = await import("@/lib/api/errors");
    const succeededAt = "2026-03-01T12:00:00+00:00";
    const refreshModels = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError({
          status: 503,
          title: "HTTP error",
          detail: "System AI settings are temporarily unavailable.",
          code: "http_503",
        }),
      )
      .mockResolvedValueOnce({
        ...OPENROUTER,
        catalog_refresh_health: "ok",
        catalog_refresh_succeeded_at: succeededAt,
        allowed_model_count: 1,
      });
    const listModels = vi
      .fn()
      .mockResolvedValueOnce([CHAT_MODEL])
      .mockResolvedValueOnce([CHAT_MODEL])
      .mockResolvedValueOnce([{ ...CHAT_MODEL, capability_status: "verified" }]);
    const listProviders = vi.fn().mockResolvedValue([
      {
        ...OPENROUTER,
        catalog_refresh_health: "stale",
        catalog_refresh_succeeded_at: "2026-03-01T11:00:00+00:00",
      },
    ]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={listProviders}
        listModels={listModels}
        refreshModels={refreshModels}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("tab", { name: "Models" }));
    expect(await screen.findByText("GPT-4o mini")).toBeInTheDocument();
    const refreshBtn = screen.getByRole("button", { name: "Refresh models" });
    expect(refreshBtn).toHaveAttribute("title", "Refresh models");
    expect(refreshBtn.textContent).not.toMatch(/Refresh models/);
    expect(
      refreshBtn.querySelectorAll(".kern-ai-connection__refresh-icon path"),
    ).toHaveLength(8);
    expect(
      refreshBtn.querySelector(".kern-ai-connection__refresh-icon linearGradient"),
    ).not.toBeNull();
    expect(
      refreshBtn.querySelector(".kern-ai-connection__refresh-icon filter"),
    ).toBeNull();
    expect(
      refreshBtn.querySelector(".kern-ai-connection__refresh-icon-depth"),
    ).not.toBeNull();
    const statusRow = document.querySelector(
      ".kern-ai-connection__models-refresh-row",
    );
    expect(statusRow).not.toBeNull();
    expect(statusRow).toHaveTextContent(/Catalog: stale/);
    expect(statusRow).toHaveTextContent(
      `Last updated ${formatTimestamp("2026-03-01T11:00:00+00:00")}`,
    );
    expect(statusRow?.querySelector(".kern-source-status.is-setup")).not.toBeNull();
    expect(statusRow?.contains(refreshBtn)).toBe(true);

    await user.click(refreshBtn);
    expect(
      await screen.findByText("System AI settings are temporarily unavailable."),
    ).toBeInTheDocument();
    expect(refreshModels).toHaveBeenCalledTimes(1);
    expect(refreshModels.mock.calls[0][0]).toBe("csrf");
    expect(refreshModels.mock.calls[0][1]).toBe("openrouter");

    await user.click(screen.getByRole("button", { name: "Refresh models" }));
    await waitFor(() => expect(refreshModels).toHaveBeenCalledTimes(2));
    expect(listModels.mock.calls.length).toBeGreaterThanOrEqual(2);
    expect(
      await screen.findByText(
        `Catalog: ok · Last updated ${formatTimestamp(succeededAt)}`,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Model catalog refreshed/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Last success/i)).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Refresh models" }).querySelector(
        ".kern-loader",
      ),
    ).toBeNull();
  });

  it("does not show Refresh models for Ollama", async () => {
    const user = userEvent.setup();
    asAdmin();
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OLLAMA]}
        listModels={async () => []}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("tab", { name: "Models" }));
    expect(
      screen.queryByRole("button", { name: "Refresh models" }),
    ).not.toBeInTheDocument();
  });

  it("Instrument filter buttons cover All, Chat, Embedding, and Allowed", async () => {
    const user = userEvent.setup();
    asAdmin();
    const disabledEmbed: ProviderModel = {
      ...EMBED_MODEL,
      enabled: false,
    };
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={async () => [CHAT_MODEL, disabledEmbed]}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("tab", { name: "Models" }));
    expect(await screen.findByText("GPT-4o mini")).toBeInTheDocument();
    expect(screen.getByText("text embedding 3 small")).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: "Filter models" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Filter models" })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "All models" }),
    ).toHaveClass("kern-hub-tab");
    expect(
      screen.getByRole("button", { name: "All models" }),
    ).toHaveAttribute("aria-pressed", "true");

    await user.click(screen.getByRole("button", { name: "Chat" }));
    expect(screen.getByRole("button", { name: "Chat" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByText("GPT-4o mini")).toBeInTheDocument();
    expect(screen.queryByText("text embedding 3 small")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Embedding" }));
    expect(screen.getByText("text embedding 3 small")).toBeInTheDocument();
    expect(screen.queryByText("GPT-4o mini")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Allowed" }));
    expect(screen.getByText("GPT-4o mini")).toBeInTheDocument();
    expect(screen.queryByText("text embedding 3 small")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "All models" }));
    expect(screen.getByText("GPT-4o mini")).toBeInTheDocument();
    expect(screen.getByText("text embedding 3 small")).toBeInTheDocument();
  });

  it("dismisses the connection dialog via Close, Escape, and backdrop", async () => {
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
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /dismiss dialog/i }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("shows disabled catalog models with switches and searches them", async () => {
    const user = userEvent.setup();
    asAdmin();
    const disabledEmbed: ProviderModel = {
      ...EMBED_MODEL,
      enabled: false,
    };
    const listModels = vi.fn().mockResolvedValue([CHAT_MODEL, disabledEmbed]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={listModels}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("tab", { name: "Models" }));
    expect(await screen.findByText("GPT-4o mini")).toBeInTheDocument();
    expect(screen.getByText("text embedding 3 small")).toBeInTheDocument();
    expect(
      screen.getByRole("switch", { name: "Allow text embedding 3 small" }),
    ).toHaveAttribute("aria-checked", "false");
    expect(
      screen.getByRole("switch", { name: "Disable GPT-4o mini" }),
    ).toHaveAttribute("aria-checked", "true");

    await user.type(
      screen.getByLabelText("Search models"),
      "text-embedding-3-small",
    );
    expect(screen.getByText("text embedding 3 small")).toBeInTheDocument();
    expect(screen.queryByText("GPT-4o mini")).not.toBeInTheDocument();
  });

  it("toggling allowlist updates the row, provider count, and eligible defaults", async () => {
    const user = userEvent.setup();
    asAdmin();
    const disabledEmbed: ProviderModel = {
      ...EMBED_MODEL,
      enabled: false,
    };
    const enabledEmbed: ProviderModel = {
      ...EMBED_MODEL,
      enabled: true,
    };
    const setModelEnabled = vi.fn().mockResolvedValue(enabledEmbed);
    const listEligibleModels = vi.fn().mockResolvedValue([enabledEmbed]);
    const listProviders = vi
      .fn()
      .mockResolvedValueOnce([OPENROUTER])
      .mockResolvedValue([{ ...OPENROUTER, allowed_model_count: 2 }]);
    const listModels = vi
      .fn()
      .mockResolvedValueOnce([CHAT_MODEL, disabledEmbed])
      .mockResolvedValue([CHAT_MODEL, enabledEmbed]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={listProviders}
        listModels={listModels}
        listEligibleModels={listEligibleModels}
        setModelEnabled={setModelEnabled}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("tab", { name: "Models" }));
    await user.click(
      await screen.findByRole("switch", {
        name: "Allow text embedding 3 small",
      }),
    );
    await waitFor(() => expect(setModelEnabled).toHaveBeenCalled());
    expect(setModelEnabled.mock.calls[0]).toEqual([
      "csrf",
      "openrouter",
      "openai/text-embedding-3-small",
      true,
      expect.objectContaining({ baseUrl: "" }),
    ]);
    expect(
      await screen.findByRole("switch", {
        name: "Disable text embedding 3 small",
      }),
    ).toHaveAttribute("aria-checked", "true");
    await waitFor(() =>
      expect(listEligibleModels).toHaveBeenCalledWith(
        "openrouter",
        "embedding",
        expect.anything(),
      ),
    );
    expect(listEligibleModels).toHaveBeenCalledWith(
      "openrouter",
      "chat",
      expect.anything(),
    );
  });

  it("switching off sends enabled=false", async () => {
    const user = userEvent.setup();
    asAdmin();
    const setModelEnabled = vi.fn().mockResolvedValue({
      ...CHAT_MODEL,
      enabled: false,
    });
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={async () => [CHAT_MODEL]}
        listEligibleModels={async () => []}
        setModelEnabled={setModelEnabled}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("tab", { name: "Models" }));
    await user.click(
      await screen.findByRole("switch", { name: "Disable GPT-4o mini" }),
    );
    await waitFor(() => expect(setModelEnabled).toHaveBeenCalled());
    expect(setModelEnabled.mock.calls[0][3]).toBe(false);
  });

  it("failed disable restores previous switch state and shows actionable error", async () => {
    const user = userEvent.setup();
    asAdmin();
    const { ApiError } = await import("@/lib/api/errors");
    const setModelEnabled = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "HTTP error",
        detail: "model is used by AI defaults; change defaults before disabling",
        code: "http_409",
      }),
    );
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listModels={async () => [CHAT_MODEL]}
        listEligibleModels={async () => []}
        setModelEnabled={setModelEnabled}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("tab", { name: "Models" }));
    const toggle = await screen.findByRole("switch", {
      name: "Disable GPT-4o mini",
    });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await user.click(toggle);
    await waitFor(() => expect(setModelEnabled).toHaveBeenCalled());
    expect(
      await screen.findByText(
        "Change the Chat or Embedding default before disabling this model.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("switch", { name: "Disable GPT-4o mini" }),
    ).toHaveAttribute("aria-checked", "true");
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

  it("Edit Connect reuses stored API key, shows brand loader, and keeps errors in the dialog", async () => {
    const user = userEvent.setup();
    asAdmin();
    let resolveUpdate: (card: ProviderCard) => void = () => undefined;
    const updateConnection = vi.fn().mockImplementation(
      () =>
        new Promise<ProviderCard>((resolve) => {
          resolveUpdate = resolve;
        }),
    );
    const listModels = vi.fn().mockResolvedValue([CHAT_MODEL]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        updateConnection={updateConnection}
        listModels={listModels}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByRole("heading", { name: "OpenRouter" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Connect" }));
    expect(dialog.querySelector(".kern-ai-connection")).toHaveAttribute(
      "aria-busy",
      "true",
    );
    expect(
      dialog.querySelector(".kern-ai-connection__busy-overlay .kern-loader"),
    ).not.toBeNull();
    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Connecting",
    );
    expect(
      within(dialog).getByRole("button", { name: "Connect" }),
    ).toBeDisabled();
    expect(screen.queryByText("Connecting…")).not.toBeInTheDocument();

    await waitFor(() => expect(updateConnection).toHaveBeenCalled());
    expect(updateConnection.mock.calls[0][2]).toEqual({
      base_url: "https://openrouter.ai/api/v1",
      api_key: null,
    });
    resolveUpdate(OPENROUTER);
    await waitFor(() =>
      expect(screen.getByRole("tab", { name: "Models" })).toHaveAttribute(
        "aria-selected",
        "true",
      ),
    );
  });

  it("connection failures stay in the dialog and do not duplicate on the page", async () => {
    const user = userEvent.setup();
    asAdmin();
    const { ApiError } = await import("@/lib/api/errors");
    const updateConnection = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "Conflict",
        detail: "openrouter_api_key is required to configure OpenRouter",
        code: "http_409",
      }),
    );
    const listModels = vi.fn().mockResolvedValue([CHAT_MODEL]);
    render(
      <AiProvidersPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        updateConnection={updateConnection}
        listModels={listModels}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(await screen.findByRole("button", { name: "Connect" }));
    await waitFor(() => expect(updateConnection).toHaveBeenCalled());
    const alerts = screen.getAllByRole("alert");
    expect(alerts).toHaveLength(1);
    expect(alerts[0]).toHaveTextContent(
      "openrouter_api_key is required to configure OpenRouter",
    );
    expect(alerts[0].closest("[role='dialog']")).not.toBeNull();
  });
});

describe("AI Defaults UX", () => {
  beforeEach(() => {
    clearAuthSession();
  });

  it("offers SoftSelect chat, embedding, and judge pickers from eligible models only", async () => {
    const user = userEvent.setup();
    asAdmin();
    const disabled: ProviderCard = { ...OLLAMA, status: "disabled" };
    const listEligibleModels = vi
      .fn()
      .mockImplementation(
        async (provider: string, purpose: "chat" | "embedding" | "judge") => {
          if (provider !== "openrouter") {
            return [];
          }
          if (purpose === "chat" || purpose === "judge") {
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
    const chatDefault = await screen.findByRole("combobox", {
      name: "Chat default",
    });
    const embeddingDefault = screen.getByRole("combobox", {
      name: "Embedding default",
    });
    const judgeDefault = screen.getByRole("combobox", {
      name: "Judge default",
    });
    expect(
      screen.queryByLabelText("Chat provider"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText("Embedding provider"),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();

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
    expect(listEligibleModels).toHaveBeenCalledWith(
      "openrouter",
      "judge",
      expect.objectContaining({ baseUrl: "" }),
    );
    await waitFor(() =>
      expect(chatDefault).toHaveTextContent("Select a chat model"),
    );
    expect(judgeDefault).toHaveTextContent("No Judge default (unset)");

    await user.click(chatDefault);
    const chatList = await screen.findByRole("listbox");
    expect(
      within(chatList).getByRole("option", {
        name: "OpenRouter — openai/gpt-4o-mini",
      }),
    ).toBeInTheDocument();
    expect(
      within(chatList).queryByRole("option", {
        name: /text-embedding-3-small/i,
      }),
    ).not.toBeInTheDocument();
    expect(
      within(chatList).queryByRole("option", {
        name: /unknown-manual-model/i,
      }),
    ).not.toBeInTheDocument();
    await user.keyboard("{Escape}");

    await user.click(embeddingDefault);
    const embeddingList = await screen.findByRole("listbox");
    expect(
      within(embeddingList).getByRole("option", {
        name: "OpenRouter — openai/text-embedding-3-small",
      }),
    ).toBeInTheDocument();
    expect(
      within(embeddingList).queryByRole("option", {
        name: /gpt-4o-mini/i,
      }),
    ).not.toBeInTheDocument();
    expect(
      within(embeddingList).queryByRole("option", {
        name: /unknown-manual-model/i,
      }),
    ).not.toBeInTheDocument();
    expect(
      within(embeddingList).queryByRole("option", { name: /Ollama/i }),
    ).not.toBeInTheDocument();
    await user.keyboard("{Escape}");

    await user.click(judgeDefault);
    const judgeList = await screen.findByRole("listbox");
    expect(
      within(judgeList).getByRole("option", {
        name: "No Judge default (unset)",
      }),
    ).toBeInTheDocument();
    expect(
      within(judgeList).getByRole("option", {
        name: "OpenRouter — openai/gpt-4o-mini",
      }),
    ).toBeInTheDocument();
    expect(
      within(judgeList).queryByRole("option", {
        name: /text-embedding-3-small/i,
      }),
    ).not.toBeInTheDocument();
  });

  it("omits untouched Judge keys and sends clear/select when Judge is edited", async () => {
    const user = userEvent.setup();
    asAdmin();
    const saveDefaults = vi.fn().mockResolvedValue({
      ...DEFAULTS,
      chat_provider: "openrouter",
      chat_model: "openai/gpt-4o-mini",
      embedding_provider: "openrouter",
      embedding_model: "openai/text-embedding-3-small",
    });
    const listEligibleModels = vi
      .fn()
      .mockImplementation(
        async (_provider: string, purpose: "chat" | "embedding" | "judge") => {
          if (purpose === "embedding") {
            return [EMBED_MODEL];
          }
          return [CHAT_MODEL];
        },
      );
    render(
      <AiDefaultsPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listEligibleModels={listEligibleModels}
        loadDefaults={async () => ({
          ...DEFAULTS,
          judge_provider: "openrouter",
          judge_model: "openai/gpt-4o-mini",
        })}
        saveDefaults={saveDefaults}
      />,
    );
    const chatDefault = await screen.findByRole("combobox", {
      name: "Chat default",
    });
    await waitFor(() =>
      expect(listEligibleModels).toHaveBeenCalledWith(
        "openrouter",
        "judge",
        expect.anything(),
      ),
    );

    await user.click(chatDefault);
    await user.click(
      await screen.findByRole("option", {
        name: "OpenRouter — openai/gpt-4o-mini",
      }),
    );
    const embeddingDefault = screen.getByRole("combobox", {
      name: "Embedding default",
    });
    await user.click(embeddingDefault);
    await user.click(
      await screen.findByRole("option", {
        name: "OpenRouter — openai/text-embedding-3-small",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveDefaults).toHaveBeenCalled());
    const omitPayload = saveDefaults.mock.calls[0][1];
    expect(omitPayload).not.toHaveProperty("judge_provider");
    expect(omitPayload).not.toHaveProperty("judge_model");

    saveDefaults.mockClear();
    const judgeDefault = screen.getByRole("combobox", {
      name: "Judge default",
    });
    await user.click(judgeDefault);
    await user.click(
      await screen.findByRole("option", {
        name: "No Judge default (unset)",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveDefaults).toHaveBeenCalled());
    expect(saveDefaults.mock.calls[0][1]).toEqual(
      expect.objectContaining({
        judge_provider: null,
        judge_model: null,
      }),
    );
  });

  it("shows saved-but-ineligible Judge and still saves Chat without clearing Judge", async () => {
    const user = userEvent.setup();
    asAdmin();
    const saveDefaults = vi.fn().mockResolvedValue({
      ...DEFAULTS,
      chat_provider: "openrouter",
      chat_model: "openai/gpt-4o-mini",
      judge_provider: "openrouter",
      judge_model: "retired/judge-model",
    });
    render(
      <AiDefaultsPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listEligibleModels={async (_provider, purpose) => {
          if (purpose === "embedding") {
            return [EMBED_MODEL];
          }
          return [CHAT_MODEL];
        }}
        loadDefaults={async () => ({
          ...DEFAULTS,
          judge_provider: "openrouter",
          judge_model: "retired/judge-model",
        })}
        saveDefaults={saveDefaults}
      />,
    );
    const judgeDefault = await screen.findByRole("combobox", {
      name: "Judge default",
    });
    await waitFor(() =>
      expect(judgeDefault).toHaveTextContent(
        /saved, no longer eligible/i,
      ),
    );
    expect(
      screen.getByText(/saved Judge is no longer eligible/i),
    ).toBeInTheDocument();

    const chatDefault = screen.getByRole("combobox", { name: "Chat default" });
    await user.click(chatDefault);
    await user.click(
      await screen.findByRole("option", {
        name: "OpenRouter — openai/gpt-4o-mini",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveDefaults).toHaveBeenCalled());
    const payload = saveDefaults.mock.calls[0][1];
    expect(payload).not.toHaveProperty("judge_provider");
    expect(payload).not.toHaveProperty("judge_model");
  });

  it("surfaces Judge options load failure without blocking Chat/Embeddings save", async () => {
    const user = userEvent.setup();
    asAdmin();
    const saveDefaults = vi.fn().mockResolvedValue({
      ...DEFAULTS,
      chat_provider: "openrouter",
      chat_model: "openai/gpt-4o-mini",
      judge_provider: "openrouter",
      judge_model: "openai/gpt-4o-mini",
    });
    render(
      <AiDefaultsPanel
        apiBaseUrl=""
        listProviders={async () => [OPENROUTER]}
        listEligibleModels={async (_provider, purpose) => {
          if (purpose === "judge") {
            throw new Error("judge options unavailable");
          }
          if (purpose === "embedding") {
            return [EMBED_MODEL];
          }
          return [CHAT_MODEL];
        }}
        loadDefaults={async () => ({
          ...DEFAULTS,
          judge_provider: "openrouter",
          judge_model: "openai/gpt-4o-mini",
        })}
        saveDefaults={saveDefaults}
      />,
    );
    const judgeDefault = await screen.findByRole("combobox", {
      name: "Judge default",
    });
    await waitFor(() =>
      expect(
        screen.getByText(/judge options unavailable|Could not load Judge/i),
      ).toBeInTheDocument(),
    );
    expect(judgeDefault).toHaveTextContent(/OpenRouter — openai\/gpt-4o-mini/);
    expect(judgeDefault).not.toHaveTextContent(/no longer eligible/i);
    expect(
      screen.queryByText(/saved Judge is no longer eligible/i),
    ).not.toBeInTheDocument();

    const chatDefault = screen.getByRole("combobox", { name: "Chat default" });
    await user.click(chatDefault);
    await user.click(
      await screen.findByRole("option", {
        name: "OpenRouter — openai/gpt-4o-mini",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveDefaults).toHaveBeenCalled());
    const payload = saveDefaults.mock.calls[0][1];
    expect(payload).not.toHaveProperty("judge_provider");
    expect(payload).not.toHaveProperty("judge_model");
  });
});
