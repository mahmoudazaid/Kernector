import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { WorkspaceAiSettingsPanel } from "@/components/settings/WorkspaceAiSettingsPanel";
import { ApiError } from "@/lib/api/errors";
import { clearAuthSession, setAuthSession } from "@/lib/auth/session-store";

const PROVIDERS = [
  {
    provider: "openai",
    supported_purposes: ["chat", "rewrite", "embedding", "judge"],
    custom_base_url: false,
    model_discovery: false,
    parameters: ["temperature"],
    integration_available: true,
  },
  {
    provider: "anthropic",
    supported_purposes: ["chat", "rewrite", "judge"],
    custom_base_url: false,
    model_discovery: false,
    parameters: ["temperature"],
    integration_available: false,
  },
];

const ACTIVE_CREDENTIAL = {
  credential_id: "cred_1",
  workspace_id: "ws",
  provider: "openai",
  key_hint: "0001",
  status: "active" as const,
  encryption_key_version: 1,
  created_by: "usr",
  created_at: "t0",
  updated_at: "t0",
  rotated_at: null,
};

describe("WorkspaceAiSettingsPanel", () => {
  beforeEach(() => {
    clearAuthSession();
    setAuthSession({
      user: { user_id: "usr_test", username: "tester" },
      csrfToken: "csrf-test",
      preferencesStatus: "ready",
    });
  });

  it("centers the brand loader in the main-pane wait recipe while loading", () => {
    const { container } = render(
      <WorkspaceAiSettingsPanel
        loadProviders={() => new Promise(() => {})}
        loadCredentials={() => new Promise(() => {})}
        loadProfiles={() => new Promise(() => {})}
      />,
    );

    const busy = container.querySelector(".kern-settings[aria-busy='true']");
    expect(busy).not.toBeNull();
    expect(busy?.querySelector(".kern-content-state")).not.toBeNull();
    expect(busy?.querySelector(".kern-loader")).not.toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(
      /loading workspace ai settings/i,
    );
    expect(screen.queryByText(/^loading…$/i)).toBeNull();
  });

  it("loads providers and marks unavailable integrations as disabled", async () => {
    render(
      <WorkspaceAiSettingsPanel
        loadProviders={vi.fn().mockResolvedValue(PROVIDERS)}
        loadCredentials={vi.fn().mockResolvedValue([])}
        loadProfiles={vi.fn().mockResolvedValue([])}
      />,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Workspace AI" })).toBeInTheDocument();
    });
    expect(screen.getByRole("radio", { name: /openai/i })).toBeEnabled();
    expect(screen.getByRole("radio", { name: /anthropic.*coming later/i })).toBeDisabled();
  });

  it("renders a stable denied state on 403 without editable controls", async () => {
    render(
      <WorkspaceAiSettingsPanel
        loadProviders={vi.fn().mockRejectedValue(
          new ApiError({
            status: 403,
            title: "Forbidden",
            detail: "Forbidden.",
            code: "forbidden",
          }),
        )}
        loadCredentials={vi.fn().mockResolvedValue([])}
        loadProfiles={vi.fn().mockResolvedValue([])}
      />,
    );

    await waitFor(() => {
      expect(
        screen.getByRole("status", {
          name: /do not have permission to manage workspace AI settings/i,
        }),
      ).toBeInTheDocument();
    });
    expect(screen.queryByLabelText(/api key/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("radiogroup")).not.toBeInTheDocument();
  });

  it("shows disabled lifecycle state from credential metadata", async () => {
    render(
      <WorkspaceAiSettingsPanel
        loadProviders={vi.fn().mockResolvedValue(PROVIDERS)}
        loadCredentials={vi.fn().mockResolvedValue([
          { ...ACTIVE_CREDENTIAL, status: "disabled" },
        ])}
        loadProfiles={vi.fn().mockResolvedValue([])}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/status:\s*disabled/i)).toBeInTheDocument();
    });
  });

  it("saves a credential through injectable create without keeping the secret in the DOM value after submit", async () => {
    const user = userEvent.setup();
    const createCredential = vi.fn().mockResolvedValue(ACTIVE_CREDENTIAL);
    const loadCredentials = vi
      .fn()
      .mockResolvedValueOnce([])
      .mockResolvedValue([ACTIVE_CREDENTIAL]);

    render(
      <WorkspaceAiSettingsPanel
        loadProviders={vi.fn().mockResolvedValue(PROVIDERS)}
        loadCredentials={loadCredentials}
        loadProfiles={vi.fn().mockResolvedValue([])}
        createCredential={createCredential}
      />,
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/api key/i)).toBeInTheDocument();
    });
    const secret = screen.getByLabelText(/api key/i);
    await user.type(secret, "super-secret-browser-key");
    await user.click(screen.getByRole("button", { name: /save key/i }));

    await waitFor(() => {
      expect(createCredential).toHaveBeenCalledWith(
        "openai",
        "super-secret-browser-key",
        "csrf-test",
      );
    });
    expect((secret as HTMLInputElement).value).toBe("");
  });

  it("announces probe invalid-key outcomes", async () => {
    const user = userEvent.setup();
    const testCredential = vi.fn().mockResolvedValue({ outcome: "invalid-key" });
    render(
      <WorkspaceAiSettingsPanel
        loadProviders={vi.fn().mockResolvedValue(PROVIDERS)}
        loadCredentials={vi.fn().mockResolvedValue([ACTIVE_CREDENTIAL])}
        loadProfiles={vi.fn().mockResolvedValue([])}
        testCredential={testCredential}
      />,
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /test connection/i }),
      ).toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: /test connection/i }));
    await waitFor(() => {
      expect(screen.getByText(/status:\s*invalid key/i)).toBeInTheDocument();
    });
  });

  it("exposes accessible labels for the shared form", async () => {
    render(
      <WorkspaceAiSettingsPanel
        loadProviders={vi.fn().mockResolvedValue(PROVIDERS)}
        loadCredentials={vi.fn().mockResolvedValue([])}
        loadProfiles={vi.fn().mockResolvedValue([])}
      />,
    );

    await waitFor(() => {
      expect(screen.getByRole("radiogroup", { name: /ai provider/i })).toBeInTheDocument();
    });
    const form = screen.getByRole("heading", { name: "Credential" }).closest("form");
    expect(form).not.toBeNull();
    expect(within(form as HTMLElement).getByLabelText(/api key/i)).toHaveAttribute(
      "type",
      "password",
    );
    expect(screen.getByRole("combobox", { name: /^purpose$/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/^model id$/i)).toBeInTheDocument();
  });
});
