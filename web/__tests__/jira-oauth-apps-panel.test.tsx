import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { JiraOAuthAppsPanel } from "@/components/settings/JiraOAuthAppsPanel";
import type { JiraOAuthAppCard } from "@/lib/api/system-jira-oauth";
import { clearAuthSession, setAuthSession } from "@/lib/auth/session-store";

const CLOUD_UNCONFIGURED: JiraOAuthAppCard = {
  edition: "cloud",
  client_id: null,
  redirect_uri: null,
  frontend_redirect: null,
  credential_status: "missing",
  credential_key_hint: null,
  complete: false,
  updated_at: null,
};

const DC_UNCONFIGURED: JiraOAuthAppCard = {
  ...CLOUD_UNCONFIGURED,
  edition: "data_center",
};

const CLOUD_INCOMPLETE: JiraOAuthAppCard = {
  edition: "cloud",
  client_id: "cloud-id",
  redirect_uri: "http://localhost:3000/api/v1/connectors/jira/oauth/callback",
  frontend_redirect: null,
  credential_status: "active",
  credential_key_hint: "cret",
  complete: false,
  updated_at: "2020-01-01T00:00:00+00:00",
};

const DC_COMPLETE: JiraOAuthAppCard = {
  edition: "data_center",
  client_id: "dc-id",
  redirect_uri: "http://localhost:3000/api/v1/connectors/jira/oauth/callback",
  frontend_redirect: "http://localhost:3000/documents",
  credential_status: "active",
  credential_key_hint: "hint",
  complete: true,
  updated_at: "2020-01-01T00:00:00+00:00",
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

describe("JiraOAuthAppsPanel", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    clearAuthSession();
  });

  it("shows the brand loader while Jira OAuth settings load", () => {
    asAdmin();
    render(
      <JiraOAuthAppsPanel
        apiBaseUrl=""
        listApps={() => new Promise(() => {})}
      />,
    );

    expect(
      screen.queryByRole("heading", { name: "Jira OAuth applications" }),
    ).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(
      /loading jira oauth settings/i,
    );
  });

  it("requires System Admin permission in the settings column", async () => {
    setAuthSession({
      user: { user_id: "usr_1", username: "member", permissions: [] },
      csrfToken: "csrf",
      preferencesStatus: "ready",
      preferences: null,
    });
    const { container } = render(
      <JiraOAuthAppsPanel apiBaseUrl="" listApps={async () => []} />,
    );

    expect(
      await screen.findByRole("heading", {
        name: "Jira OAuth applications",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/System Admin permission is required/i),
    ).toBeInTheDocument();
    expect(container.querySelector(".kern-settings")).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("uses Instrument settings chrome, fieldsets, and status pills", async () => {
    asAdmin();
    const { container } = render(
      <JiraOAuthAppsPanel
        apiBaseUrl=""
        listApps={async () => [CLOUD_UNCONFIGURED, DC_UNCONFIGURED]}
      />,
    );

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Jira OAuth applications",
      }),
    ).toBeInTheDocument();

    const root = container.querySelector(".kern-settings");
    expect(root).not.toBeNull();
    expect(container.querySelector(".kern-field")).toBeNull();
    expect(container.querySelector(".kern-input")).toBeNull();
    expect(screen.queryByText(/^Status:/)).toBeNull();

    const cloud = screen.getByRole("group", { name: "Jira Cloud" });
    const dataCenter = screen.getByRole("group", { name: "Jira Data Center" });
    expect(cloud.className).toContain("kern-settings-fieldset");
    expect(dataCenter.className).toContain("kern-settings-fieldset");

    expect(within(cloud).getByText("Not configured").className).toBe(
      "kern-source-status is-muted",
    );
    expect(within(dataCenter).getByText("Not configured").className).toBe(
      "kern-source-status is-muted",
    );

    const clientId = within(cloud).getByLabelText("Client ID");
    expect(clientId).toHaveClass("kern-settings-input");
    expect(within(cloud).getByLabelText("Redirect URI")).toHaveClass(
      "kern-settings-input",
    );
    expect(within(cloud).getByLabelText("Frontend redirect")).toHaveClass(
      "kern-settings-input",
    );
    expect(within(cloud).getByLabelText("Client secret")).toHaveClass(
      "kern-settings-input",
    );
    expect(within(cloud).getByRole("button", { name: "Save" })).toHaveClass(
      "kern-btn",
    );
  });

  it("maps Complete and Incomplete onto the shared status pills", async () => {
    asAdmin();
    render(
      <JiraOAuthAppsPanel
        apiBaseUrl=""
        listApps={async () => [CLOUD_INCOMPLETE, DC_COMPLETE]}
      />,
    );

    const cloud = await screen.findByRole("group", { name: "Jira Cloud" });
    const dataCenter = screen.getByRole("group", { name: "Jira Data Center" });

    expect(within(cloud).getByText("Incomplete").className).toBe(
      "kern-source-status is-setup",
    );
    expect(within(dataCenter).getByText("Complete").className).toBe(
      "kern-source-status",
    );
    expect(within(dataCenter).getByText("Secret hint …hint")).toBeInTheDocument();
    expect(
      within(dataCenter).getByLabelText("Client secret (leave blank to keep)"),
    ).toBeInTheDocument();
  });

  it("saves an edition without rewriting a blank secret", async () => {
    asAdmin();
    const upsertApp = vi.fn(async () => DC_COMPLETE);
    render(
      <JiraOAuthAppsPanel
        apiBaseUrl=""
        listApps={async () => [CLOUD_UNCONFIGURED, DC_COMPLETE]}
        upsertApp={upsertApp}
      />,
    );

    const dataCenter = await screen.findByRole("group", {
      name: "Jira Data Center",
    });
    const user = userEvent.setup();
    await user.clear(within(dataCenter).getByLabelText("Client ID"));
    await user.type(within(dataCenter).getByLabelText("Client ID"), "dc-id-2");
    await user.click(within(dataCenter).getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(upsertApp).toHaveBeenCalledTimes(1);
    });
    expect(upsertApp).toHaveBeenCalledWith(
      "data_center",
      {
        client_id: "dc-id-2",
        redirect_uri:
          "http://localhost:3000/api/v1/connectors/jira/oauth/callback",
        frontend_redirect: "http://localhost:3000/documents",
        client_secret: undefined,
      },
      "csrf",
      { baseUrl: "" },
    );
  });
});
