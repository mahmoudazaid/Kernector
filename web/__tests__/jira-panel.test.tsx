import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { JiraPanel } from "@/components/documents/JiraPanel";
import { ApiError } from "@/lib/api/errors";
import type {
  JiraConfigurationResponse,
  JiraStatusResponse,
} from "@/lib/api/connectors";

const ACME = {
  instance_id: "cloud-acme",
  cloud_id: "cloud-acme",
  name: "Acme",
  url: "https://acme.atlassian.net",
};
const BETA = {
  instance_id: "cloud-beta",
  cloud_id: "cloud-beta",
  name: "Beta",
  url: "https://beta.atlassian.net",
};
const DC_SERVER = {
  instance_id: "SRV-1",
  cloud_id: "SRV-1",
  name: "Example Jira",
  url: "https://jira.example.com",
};

const emptyConfig: JiraConfigurationResponse = {
  edition: null,
  base_url: null,
  version: 0,
  url_provenance: null,
  http_grandfather_warning: false,
};

const cloudConfig: JiraConfigurationResponse = {
  edition: "cloud",
  base_url: null,
  version: 1,
  url_provenance: "hub_admin",
  http_grandfather_warning: false,
};

const dcConfig: JiraConfigurationResponse = {
  edition: "data_center",
  base_url: "https://jira.example.com",
  version: 1,
  url_provenance: "hub_admin",
  http_grandfather_warning: false,
};

const disconnected: JiraStatusResponse = {
  mode: "cloud",
  available: true,
  oauth_ready: true,
  pat_connect_available: false,
  connected: false,
  account_name: null,
  site: null,
  project_keys: [],
  document_count: 0,
  last_sync: null,
  reauthorization_required: false,
  setup_required: false,
  connection_state: "disconnected",
  sync_scope: null,
  http_grandfather_warning: false,
};

const ready: JiraStatusResponse = {
  ...disconnected,
  connected: true,
  account_name: "Ada",
  site: ACME,
  project_keys: ["ENG", "OPS"],
  document_count: 4,
  connection_state: "ready",
  sync_scope: "Acme · ENG, OPS",
};

const notConfigured: JiraStatusResponse = {
  ...disconnected,
  mode: null,
  oauth_ready: false,
  connection_state: "not_configured" as JiraStatusResponse["connection_state"],
};

function panelProps(
  status: JiraStatusResponse,
  config: JiraConfigurationResponse = emptyConfig,
) {
  return {
    apiBaseUrl: "http://api",
    canManageConnectors: true,
    getStatus: vi.fn().mockResolvedValue(status),
    getConfiguration: vi.fn().mockResolvedValue(config),
    putConfiguration: vi.fn().mockResolvedValue({
      ...config,
      version: (config.version ?? 0) + 1,
    }),
    listSites: vi.fn().mockResolvedValue({ items: [ACME, BETA] }),
    selectSite: vi.fn().mockResolvedValue({ site: BETA, project_keys: [] }),
    listProjects: vi.fn().mockResolvedValue({
      items: [
        { key: "ENG", name: "Engineering" },
        { key: "OPS", name: "Operations" },
      ],
      next_start_at: null,
    }),
    saveSelection: vi.fn().mockResolvedValue({ site: ACME, project_keys: ["ENG"] }),
    syncNow: vi.fn().mockResolvedValue({}),
    disconnect: vi.fn().mockResolvedValue(undefined),
    submitPat: vi.fn().mockResolvedValue({
      ...status,
      connected: true,
      site: status.site ?? DC_SERVER,
      setup_required: true,
    }),
  };
}

async function openConnectWizard() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Connect" }));
  expect(
    await screen.findByRole("dialog", { name: /choose jira edition|configure connection/i }),
  ).toBeInTheDocument();
  return user;
}

async function continueToConfigure(
  user: Awaited<ReturnType<typeof openConnectWizard>>,
) {
  if (screen.queryByRole("dialog", { name: /choose jira edition/i })) {
    await user.click(screen.getByRole("button", { name: "Continue" }));
  }
  expect(
    await screen.findByRole("dialog", { name: /configure connection/i }),
  ).toBeInTheDocument();
}

describe("JiraPanel", () => {
  it("shows a single Jira card with Connect when disconnected", async () => {
    render(<JiraPanel {...panelProps(disconnected, cloudConfig)} />);

    expect(await screen.findByRole("heading", { name: "Jira" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Connect" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /save configuration/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /jira edition/i })).not.toBeInTheDocument();
  });

  it("explains a callback with no accessible Jira site", async () => {
    render(<JiraPanel {...panelProps(disconnected, cloudConfig)} oauthCallback="no_site" />);

    expect(await screen.findByRole("alert")).toHaveTextContent(/no Jira Cloud site/i);
  });

  it("shows the site and projects and syncs", async () => {
    const user = userEvent.setup();
    const props = panelProps(ready, cloudConfig);
    render(<JiraPanel {...props} />);

    expect(await screen.findByText("Acme")).toBeInTheDocument();
    expect(screen.getByText("ENG, OPS")).toBeInTheDocument();
    expect(screen.getByText(/Cloud · Project issues/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Sync" }));

    await waitFor(() => expect(props.syncNow).toHaveBeenCalledTimes(1));
  });

  it("confirms before deselecting a project with synced documents", async () => {
    const user = userEvent.setup();
    const props = panelProps(ready, cloudConfig);
    render(<JiraPanel {...props} />);

    await user.click(await screen.findByRole("button", { name: "Browse" }));
    await user.click(await screen.findByRole("checkbox", { name: /OPS/ }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    const dialog = await screen.findByRole("dialog", {
      name: /remove synced jira documents/i,
    });
    expect(dialog).toHaveTextContent(/OPS/);
    expect(props.saveSelection).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));

    await waitFor(() =>
      expect(props.saveSelection).toHaveBeenCalledWith(
        expect.objectContaining({ projectKeys: ["ENG"] }),
      ),
    );
  });

  it("confirms before switching sites with synced documents", async () => {
    const user = userEvent.setup();
    const props = panelProps(ready, cloudConfig);
    render(<JiraPanel {...props} />);

    await user.click(await screen.findByRole("button", { name: "Browse" }));
    await user.click(await screen.findByRole("button", { name: "Change site" }));
    await user.click(await screen.findByRole("radio", { name: /Beta/ }));
    await user.click(screen.getByRole("button", { name: "Continue" }));

    const dialog = await screen.findByRole("dialog", { name: /switch jira site/i });
    expect(dialog).toHaveTextContent(/Acme/);
    await user.click(within(dialog).getByRole("button", { name: "Switch site" }));

    await waitFor(() =>
      expect(props.selectSite).toHaveBeenCalledWith(
        expect.objectContaining({ cloudId: "cloud-beta" }),
      ),
    );
  });

  it("confirms before disconnecting", async () => {
    const user = userEvent.setup();
    const props = panelProps(ready, cloudConfig);
    render(<JiraPanel {...props} />);

    await user.click(await screen.findByRole("button", { name: "Disconnect" }));
    const dialog = await screen.findByRole("dialog", { name: /disconnect jira/i });
    await user.click(within(dialog).getByRole("button", { name: "Disconnect" }));

    await waitFor(() => expect(props.disconnect).toHaveBeenCalledTimes(1));
  });

  it("shows a reconnect card when reauthorization is required", async () => {
    render(
      <JiraPanel
        {...panelProps(
          {
            ...ready,
            reauthorization_required: true,
            connection_state: "reauthorization_required",
          },
          cloudConfig,
        )}
      />,
    );

    expect(await screen.findByText("Reconnect required")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reconnect" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sync" })).not.toBeInTheDocument();
  });

  it("opens the connect wizard project step after OAuth callback", async () => {
    render(
      <JiraPanel
        {...panelProps(
          {
            ...ready,
            site: null,
            project_keys: [],
            setup_required: true,
            connection_state: "site_selection_required",
          },
          cloudConfig,
        )}
        oauthCallback="connected"
      />,
    );

    expect(
      await screen.findByRole("dialog", { name: /choose a jira site|select projects/i }),
    ).toBeInTheDocument();
    expect(await screen.findByRole("radio", { name: /Acme/ })).toBeInTheDocument();
  });

  describe("Data Center mode", () => {
    const dcUnconfigured: JiraStatusResponse = {
      ...disconnected,
      mode: "data_center",
      oauth_ready: false,
      pat_connect_available: false,
      setup_required: true,
      connection_state: "setup_required",
    };
    const dcPatOnly: JiraStatusResponse = {
      ...dcUnconfigured,
      pat_connect_available: true,
    };
    const dcBoth: JiraStatusResponse = {
      ...dcUnconfigured,
      oauth_ready: true,
      pat_connect_available: true,
    };
    const dcNoProjects: JiraStatusResponse = {
      ...dcPatOnly,
      connected: true,
      site: DC_SERVER,
    };
    const dcReady: JiraStatusResponse = {
      ...dcNoProjects,
      project_keys: ["ENG", "OPS"],
      document_count: 4,
      setup_required: false,
      connection_state: "ready",
      sync_scope: "Example Jira · ENG, OPS",
    };
    const dcRejected: JiraStatusResponse = {
      ...dcReady,
      oauth_ready: true,
      pat_connect_available: true,
      reauthorization_required: true,
      setup_required: true,
      connection_state: "reauthorization_required",
    };

    it("shows unavailable auth copy in the wizard when neither flag is set", async () => {
      const user = userEvent.setup();
      render(<JiraPanel {...panelProps(dcUnconfigured, dcConfig)} />);

      expect(await screen.findByRole("heading", { name: "Jira" })).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Connect" }));
      await continueToConfigure(user);
      expect(
        await screen.findByText(/Hub connect is not configured/),
      ).toBeInTheDocument();
      expect(screen.queryByPlaceholderText("Personal Access Token")).not.toBeInTheDocument();
    });

    it("shows PAT form in the wizard when pat_connect_available", async () => {
      const user = userEvent.setup();
      render(<JiraPanel {...panelProps(dcPatOnly, dcConfig)} />);

      await user.click(await screen.findByRole("button", { name: "Connect" }));
      await continueToConfigure(user);
      await user.click(screen.getByRole("radio", { name: /personal access token/i }));
      expect(screen.getByPlaceholderText("Personal Access Token")).toHaveAttribute(
        "type",
        "password",
      );
    });

    it("shows OAuth and PAT options in the wizard when both flags are true", async () => {
      const user = userEvent.setup();
      render(<JiraPanel {...panelProps(dcBoth, dcConfig)} />);

      await user.click(await screen.findByRole("button", { name: "Connect" }));
      await continueToConfigure(user);
      expect(await screen.findByRole("radio", { name: /^OAuth$/i })).toBeInTheDocument();
      expect(
        screen.getByRole("radio", { name: /personal access token/i }),
      ).toBeInTheDocument();
    });

    it("submits PAT once from the wizard and clears the password field", async () => {
      const user = userEvent.setup();
      const submitPat = vi.fn().mockResolvedValue({
        ...dcNoProjects,
        connected: true,
        account_name: "Ada",
        setup_required: true,
      });
      const props = { ...panelProps(dcPatOnly, dcConfig), submitPat };
      render(<JiraPanel {...props} />);

      await user.click(await screen.findByRole("button", { name: "Connect" }));
      await continueToConfigure(user);
      await user.click(
        await screen.findByRole("radio", { name: /personal access token/i }),
      );
      const input = screen.getByPlaceholderText("Personal Access Token");
      await user.type(input, "secret-pat-value");
      await user.click(screen.getByRole("button", { name: "Continue" }));

      await waitFor(() =>
        expect(submitPat).toHaveBeenCalledWith(
          expect.objectContaining({ pat: "secret-pat-value" }),
        ),
      );
      expect(submitPat).toHaveBeenCalledTimes(1);
      expect(screen.queryByDisplayValue("secret-pat-value")).not.toBeInTheDocument();
      expect(screen.queryByText("secret-pat-value")).not.toBeInTheDocument();
      expect(
        await screen.findByRole("dialog", { name: /select projects/i }),
      ).toBeInTheDocument();
    });

    it("opens the project picker without a site step", async () => {
      const user = userEvent.setup();
      const props = panelProps(dcNoProjects, dcConfig);
      render(<JiraPanel {...props} />);

      await user.click(await screen.findByRole("button", { name: "Browse" }));

      expect(await screen.findByRole("checkbox", { name: /ENG/ })).toBeInTheDocument();
      expect(props.listSites).not.toHaveBeenCalled();
      expect(screen.queryByRole("button", { name: "Change site" })).not.toBeInTheDocument();
    });

    it("shows the server without a Site row and syncs", async () => {
      const user = userEvent.setup();
      const props = panelProps(dcReady, dcConfig);
      render(<JiraPanel {...props} />);

      expect(await screen.findByText("Example Jira")).toBeInTheDocument();
      expect(
        screen.getByText(/Data Center · Project issues/),
      ).toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: "Site" })).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Sync" }));

      await waitFor(() => expect(props.syncNow).toHaveBeenCalledTimes(1));
    });

    it("shows Reconnect controls when reauthorization is required", async () => {
      render(<JiraPanel {...panelProps(dcRejected, dcConfig)} />);

      expect(await screen.findByRole("alert")).toHaveTextContent(
        /rejected the workspace credential/,
      );
      expect(screen.getByRole("button", { name: "Reconnect" })).toBeInTheDocument();
      expect(
        screen.getByRole("button", {
          name: "Reconnect with Personal Access Token",
        }),
      ).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Browse" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Sync" })).not.toBeInTheDocument();
    });

    it("confirms before purging a deselected project", async () => {
      const user = userEvent.setup();
      const props = panelProps(dcReady, dcConfig);
      render(<JiraPanel {...props} />);

      await user.click(await screen.findByRole("button", { name: "Browse" }));
      await user.click(await screen.findByRole("checkbox", { name: /OPS/ }));
      await user.click(screen.getByRole("button", { name: "Save" }));

      const dialog = await screen.findByRole("dialog", {
        name: "Remove synced Jira documents?",
      });
      await user.click(within(dialog).getByRole("button", { name: "Remove" }));
      await waitFor(() =>
        expect(props.saveSelection).toHaveBeenCalledWith(
          expect.objectContaining({ projectKeys: ["ENG"] }),
        ),
      );
    });

    it("disconnects the Hub credential for the workspace", async () => {
      const user = userEvent.setup();
      const props = panelProps(dcReady, dcConfig);
      render(<JiraPanel {...props} />);

      await user.click(await screen.findByRole("button", { name: "Disconnect" }));
      const dialog = await screen.findByRole("dialog", {
        name: "Disconnect Jira Data Center?",
      });
      expect(dialog).toHaveTextContent(/Hub credential/);
      await user.click(within(dialog).getByRole("button", { name: "Disconnect" }));

      await waitFor(() => expect(props.disconnect).toHaveBeenCalledTimes(1));
    });
  });

  describe("connect wizard", () => {
    it("lets an admin choose Data Center, set URL, and persist on continue", async () => {
      const putConfiguration = vi.fn().mockResolvedValue({
        edition: "data_center",
        base_url: "https://jira.example.com",
        version: 1,
        url_provenance: "hub_admin",
        http_grandfather_warning: false,
      });
      const submitPat = vi.fn().mockResolvedValue({
        ...disconnected,
        mode: "data_center",
        oauth_ready: false,
        pat_connect_available: true,
        connected: true,
        account_name: "Ada",
        site: { cloud_id: "dc:https://jira.example.com", name: "Example Jira" },
        setup_required: true,
        connection_state: "setup_required",
      });
      const props = {
        ...panelProps(notConfigured, emptyConfig),
        putConfiguration,
        submitPat,
      };
      render(<JiraPanel {...props} />);
      const user = await openConnectWizard();

      expect(
        screen.getByRole("radiogroup", { name: /jira edition/i }),
      ).toBeInTheDocument();
      expect(screen.getByRole("radio", { name: /jira cloud/i })).not.toBeChecked();
      expect(
        screen.getByRole("radio", { name: /jira data center/i }),
      ).not.toBeChecked();
      expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();

      await user.click(screen.getByRole("radio", { name: /jira data center/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));

      // From not_configured, DC OAuth is not offered (needs Hub OAuth settings).
      expect(screen.queryByRole("radio", { name: /^OAuth$/i })).not.toBeInTheDocument();
      const url = await screen.findByRole("textbox", { name: /base url/i });
      await user.clear(url);
      await user.type(url, "https://jira.example.com");
      await user.type(
        screen.getByPlaceholderText("Personal Access Token"),
        "dc-pat-secret",
      );
      await user.click(screen.getByRole("button", { name: "Continue" }));

      await waitFor(() =>
        expect(putConfiguration).toHaveBeenCalledWith(
          expect.objectContaining({
            edition: "data_center",
            jiraBaseUrl: "https://jira.example.com",
            expectedVersion: 0,
          }),
        ),
      );
      await waitFor(() =>
        expect(submitPat).toHaveBeenCalledWith(
          expect.objectContaining({ pat: "dc-pat-secret" }),
        ),
      );
    });

    it("preserves edition when navigating back from configure", async () => {
      render(<JiraPanel {...panelProps(notConfigured, emptyConfig)} />);
      const user = await openConnectWizard();

      await user.click(screen.getByRole("radio", { name: /jira cloud/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));
      expect(
        await screen.findByRole("dialog", { name: /configure connection/i }),
      ).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Back" }));
      expect(screen.getByRole("radio", { name: /jira cloud/i })).toBeChecked();
      expect(screen.getByRole("radio", { name: /jira data center/i })).not.toBeChecked();
    });

    it("does not ask for a PAT after switching from Data Center to Cloud", async () => {
      const assign = vi.fn();
      vi.stubGlobal("location", { ...window.location, assign });
      const putConfiguration = vi.fn().mockResolvedValue(cloudConfig);
      render(
        <JiraPanel
          {...panelProps(notConfigured, emptyConfig)}
          putConfiguration={putConfiguration}
        />,
      );
      const user = await openConnectWizard();

      await user.click(screen.getByRole("radio", { name: /jira data center/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));
      await user.click(screen.getByRole("button", { name: "Back" }));
      await user.click(screen.getByRole("radio", { name: /jira cloud/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));

      expect(
        await screen.findByText(/redirected to Atlassian/i),
      ).toBeInTheDocument();
      expect(
        screen.queryByPlaceholderText("Personal Access Token"),
      ).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Continue" }));

      await waitFor(() => expect(putConfiguration).toHaveBeenCalled());
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      await waitFor(() =>
        expect(assign).toHaveBeenCalledWith(
          "http://api/api/v1/connectors/jira/oauth/start",
        ),
      );
      vi.unstubAllGlobals();
    });

    it("starts at edition when Cloud was saved without finishing OAuth", async () => {
      const user = userEvent.setup();
      render(<JiraPanel {...panelProps(disconnected, cloudConfig)} />);

      await user.click(await screen.findByRole("button", { name: "Connect" }));
      expect(
        await screen.findByRole("dialog", { name: /choose jira edition/i }),
      ).toBeInTheDocument();
      expect(screen.getByRole("radio", { name: /jira cloud/i })).toBeChecked();

      await user.click(screen.getByRole("radio", { name: /jira data center/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));

      expect(
        await screen.findByRole("textbox", { name: /base url/i }),
      ).toBeInTheDocument();
    });

    it("does not save configuration when cancelling the wizard", async () => {
      const props = panelProps(notConfigured, emptyConfig);
      render(<JiraPanel {...props} />);
      const user = await openConnectWizard();

      await user.click(screen.getByRole("radio", { name: /jira data center/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));
      await user.type(
        await screen.findByRole("textbox", { name: /base url/i }),
        "https://jira.example.com",
      );
      await user.click(screen.getByRole("button", { name: "Cancel" }));

      expect(props.putConfiguration).not.toHaveBeenCalled();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    it("reopens at edition after cancel mid-flow", async () => {
      render(<JiraPanel {...panelProps(notConfigured, emptyConfig)} />);
      const user = await openConnectWizard();

      await user.click(screen.getByRole("radio", { name: /jira cloud/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));
      expect(
        await screen.findByRole("dialog", { name: /configure connection/i }),
      ).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Cancel" }));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

      await user.click(await screen.findByRole("button", { name: "Connect" }));
      expect(
        await screen.findByRole("dialog", { name: /choose jira edition/i }),
      ).toBeInTheDocument();
    });

    it("validates Data Center URL before continuing", async () => {
      render(<JiraPanel {...panelProps(notConfigured, emptyConfig)} />);
      const user = await openConnectWizard();

      await user.click(screen.getByRole("radio", { name: /jira data center/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));
      expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
    });

    it("completes project selection and final connect after PAT auth", async () => {
      const submitPat = vi.fn().mockResolvedValue({
        ...disconnected,
        mode: "data_center",
        connected: true,
        site: DC_SERVER,
        setup_required: true,
        connection_state: "setup_required",
        pat_connect_available: true,
        oauth_ready: false,
      });
      const saveSelection = vi.fn().mockResolvedValue({
        site: DC_SERVER,
        project_keys: ["ENG"],
      });
      const syncNow = vi.fn().mockResolvedValue({});
      const putConfiguration = vi.fn().mockResolvedValue(dcConfig);
      render(
        <JiraPanel
          {...panelProps(notConfigured, emptyConfig)}
          putConfiguration={putConfiguration}
          submitPat={submitPat}
          saveSelection={saveSelection}
          syncNow={syncNow}
          listProjects={vi.fn().mockResolvedValue({
            items: [
              { key: "ENG", name: "Engineering" },
              { key: "OPS", name: "Operations" },
            ],
            next_start_at: null,
          })}
        />,
      );
      const user = await openConnectWizard();

      await user.click(screen.getByRole("radio", { name: /jira data center/i }));
      await user.click(screen.getByRole("button", { name: "Continue" }));
      await user.type(
        await screen.findByRole("textbox", { name: /base url/i }),
        "https://jira.example.com",
      );
      await user.click(screen.getByRole("radio", { name: /personal access token/i }));
      await user.type(screen.getByPlaceholderText("Personal Access Token"), "pat-token");
      await user.click(screen.getByRole("button", { name: "Continue" }));

      await waitFor(() => expect(putConfiguration).toHaveBeenCalled());
      await waitFor(() => expect(submitPat).toHaveBeenCalled());
      await user.click(await screen.findByRole("checkbox", { name: /ENG/ }));
      await user.click(screen.getByRole("button", { name: "Continue" }));

      const review = await screen.findByRole("dialog", {
        name: /review & connect/i,
      });
      expect(within(review).getByText("Data Center")).toBeInTheDocument();
      expect(
        within(review).getByText("Personal Access Token"),
      ).toBeInTheDocument();
      expect(within(review).getByText("ENG")).toBeInTheDocument();
      expect(within(review).queryByText("pat-token")).not.toBeInTheDocument();

      await user.click(within(review).getByRole("button", { name: "Save" }));
      await waitFor(() =>
        expect(saveSelection).toHaveBeenCalledWith(
          expect.objectContaining({ projectKeys: ["ENG"] }),
        ),
      );
      await waitFor(() => expect(syncNow).toHaveBeenCalled());
    });

    it("hides Connect for members when not configured", async () => {
      render(
        <JiraPanel
          {...panelProps(notConfigured, emptyConfig)}
          canManageConnectors={false}
        />,
      );

      expect(
        await screen.findByText(/ask a workspace admin to configure jira/i),
      ).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Connect" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /save configuration/i })).not.toBeInTheDocument();
    });

    it("shows edition on the connected card kind line without save controls", async () => {
      render(<JiraPanel {...panelProps(ready, cloudConfig)} />);

      expect(
        await screen.findByText(/Cloud · Project issues/),
      ).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /save configuration/i })).not.toBeInTheDocument();
      expect(screen.queryByRole("group", { name: /jira edition/i })).not.toBeInTheDocument();
      expect(
        screen.queryByText(/disconnect before changing edition or url/i),
      ).not.toBeInTheDocument();
    });

    it("shows a grandfather warning when the status flag is set", async () => {
      render(
        <JiraPanel
          {...panelProps(
            {
              ...ready,
              mode: "data_center",
              http_grandfather_warning: true,
            } as JiraStatusResponse,
            {
              edition: "data_center",
              base_url: "http://jira.internal",
              version: 2,
              url_provenance: "legacy_http_grandfathered",
              http_grandfather_warning: true,
            },
          )}
        />,
      );

      expect(
        await screen.findByText(/HTTP base URL that is grandfathered/i),
      ).toBeInTheDocument();
    });

    it("surfaces stale_configuration_version from the wizard continue", async () => {
      const user = userEvent.setup();
      const getConfiguration = vi
        .fn()
        .mockResolvedValueOnce(cloudConfig)
        .mockResolvedValueOnce({
          ...cloudConfig,
          version: 3,
        });
      const putConfiguration = vi.fn().mockRejectedValue(
        new ApiError({
          status: 409,
          title: "Conflict",
          detail: "Configuration was updated elsewhere. Reload and try again.",
          code: "stale_configuration_version",
        }),
      );
      const props = {
        ...panelProps(disconnected, cloudConfig),
        getConfiguration,
        putConfiguration,
      };
      render(<JiraPanel {...props} />);

      await user.click(await screen.findByRole("button", { name: "Connect" }));
      await continueToConfigure(user);
      await user.click(screen.getByRole("button", { name: "Continue" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(
        /updated elsewhere|stale|reload/i,
      );
      await waitFor(() =>
        expect(putConfiguration).toHaveBeenCalledWith(
          expect.objectContaining({ expectedVersion: 1 }),
        ),
      );
    });
  });
});
