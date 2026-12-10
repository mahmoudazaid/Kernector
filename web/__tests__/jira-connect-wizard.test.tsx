import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { ComponentProps } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { JiraConnectWizard } from "@/components/documents/JiraConnectWizard";
import { ApiError } from "@/lib/api/errors";
import type {
  JiraConfigurationResponse,
  JiraStatusResponse,
} from "@/lib/api/connectors";

const emptyConfig: JiraConfigurationResponse = {
  edition: null,
  base_url: null,
  version: 0,
  url_provenance: null,
  http_grandfather_warning: false,
};

const connectedStatus: JiraStatusResponse = {
  edition: "data_center",
  available: true,
  oauth_ready: false,
  pat_connect_available: true,
  connected: true,
  account_name: "Ada",
  site: {
    instance_id: "SRV-1",
    cloud_id: "SRV-1",
    name: "Example Jira",
    url: "https://jira.example.com",
  },
  project_keys: [],
  document_count: 0,
  last_sync: null,
  reauthorization_required: false,
  setup_required: true,
  connection_state: "setup_required",
  sync_scope: null,
  http_grandfather_warning: false,
  dc_oauth_ready: false,
};

function wizardProps(
  overrides: Partial<ComponentProps<typeof JiraConnectWizard>> = {},
) {
  return {
    open: true,
    apiBaseUrl: "http://api",
    savedEdition: null as "cloud" | "data_center" | null,
    canChangeEdition: true,
    configurationVersion: 0,
    configurationBaseUrl: null as string | null,
    patConnectAvailable: false,
    notConfigured: true,
    putConfiguration: vi.fn().mockResolvedValue({
      ...emptyConfig,
      edition: "data_center",
      base_url: "https://jira.example.com",
      version: 1,
      url_provenance: "hub_admin" as const,
    }),
    submitPat: vi.fn().mockResolvedValue(connectedStatus),
    onConfigurationSaved: vi.fn(),
    onAuthenticated: vi.fn(),
    onDismiss: vi.fn(),
    ...overrides,
  };
}

async function selectEdition(
  user: ReturnType<typeof userEvent.setup>,
  name: RegExp,
) {
  await user.click(screen.getByRole("radio", { name }));
}

describe("JiraConnectWizard", () => {
  it("opens with a fixed shell and no edition preselected", () => {
    render(<JiraConnectWizard {...wizardProps()} />);

    const dialog = screen.getByRole("dialog", { name: /connect jira/i });
    expect(dialog).toHaveClass("kern-jira-connect");
    expect(dialog.querySelector(".kern-jira-connect-header")).not.toBeNull();
    expect(dialog.querySelector(".kern-jira-connect-body")).not.toBeNull();
    expect(dialog.querySelector(".kern-jira-connect-footer")).not.toBeNull();
    expect(screen.getByRole("radio", { name: /jira cloud/i })).not.toBeChecked();
    expect(
      screen.getByRole("radio", { name: /jira data center/i }),
    ).not.toBeChecked();
    expect(
      screen.queryByRole("button", { name: /continue with atlassian/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/setup steps/i)).not.toBeInTheDocument();
    expect(screen.queryByText("Projects")).not.toBeInTheDocument();
    expect(screen.queryByText("Review")).not.toBeInTheDocument();
  });

  it("does not preselect a saved edition when the modal opens", () => {
    render(
      <JiraConnectWizard
        {...wizardProps({
          savedEdition: "cloud",
          configurationVersion: 1,
          notConfigured: false,
          patConnectAvailable: false,
        })}
      />,
    );

    expect(screen.getByRole("radio", { name: /jira cloud/i })).not.toBeChecked();
    expect(
      screen.getByRole("radio", { name: /jira data center/i }),
    ).not.toBeChecked();
  });

  it("restores the saved Base URL and drops unsaved edits on reopen", async () => {
    const props = wizardProps({
      configurationBaseUrl: "https://saved.example.com",
    });
    const { rerender } = render(<JiraConnectWizard {...props} />);
    const user = userEvent.setup();

    await selectEdition(user, /jira data center/i);
    const url = screen.getByRole("textbox", { name: /base url/i });
    expect(url).toHaveValue("https://saved.example.com");
    await user.clear(url);
    await user.type(url, "https://draft.example.com");
    expect(url).toHaveValue("https://draft.example.com");
    await user.type(
      screen.getByLabelText(/^personal access token$/i),
      "draft-pat",
    );

    rerender(<JiraConnectWizard {...props} open={false} />);
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: /connect jira/i }),
      ).not.toBeInTheDocument(),
    );

    rerender(
      <JiraConnectWizard
        {...props}
        open
        configurationBaseUrl="https://saved.example.com"
      />,
    );

    expect(
      await screen.findByRole("dialog", { name: /connect jira/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /jira cloud/i })).not.toBeChecked();
    expect(
      screen.getByRole("radio", { name: /jira data center/i }),
    ).not.toBeChecked();
    expect(screen.queryByRole("textbox", { name: /base url/i })).not.toBeInTheDocument();

    await selectEdition(user, /jira data center/i);
    expect(screen.getByRole("textbox", { name: /base url/i })).toHaveValue(
      "https://saved.example.com",
    );
    expect(screen.getByLabelText(/^personal access token$/i)).toHaveValue("");
  });

  it("shows Cloud OAuth explanation and Connect only", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    const putConfiguration = vi.fn().mockResolvedValue({
      ...emptyConfig,
      edition: "cloud",
      version: 1,
    });
    const props = wizardProps({ putConfiguration });
    render(<JiraConnectWizard {...props} />);
    const user = userEvent.setup();

    await selectEdition(user, /jira cloud/i);

    expect(
      screen.getByText(/sign in with Atlassian/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Connect" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /base url/i })).not.toBeInTheDocument();
    expect(
      screen.queryByPlaceholderText("Personal Access Token"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /continue with atlassian/i }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Connect" }));

    await waitFor(() =>
      expect(putConfiguration).toHaveBeenCalledWith(
        expect.objectContaining({ edition: "cloud" }),
      ),
    );
    await waitFor(() =>
      expect(assign).toHaveBeenCalledWith(
        "http://api/api/v1/connectors/jira/oauth/start",
      ),
    );
    vi.unstubAllGlobals();
  });

  it("always shows Data Center Base URL and PAT with show/hide, even when Hub env is unset", async () => {
    render(
      <JiraConnectWizard
        {...wizardProps({
          patConnectAvailable: false,
          notConfigured: false,
          savedEdition: null,
        })}
      />,
    );
    const user = userEvent.setup();
    await selectEdition(user, /jira data center/i);

    expect(
      screen.queryByText(/Hub connect is not configured/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /authentication/i })).not.toBeInTheDocument();
    const url = screen.getByRole("textbox", { name: /base url/i });
    expect(url).toHaveAttribute("placeholder", "https://jira.example.com");
    const pat = screen.getByLabelText(/^personal access token$/i);
    expect(pat).toHaveAttribute("type", "password");
    expect(
      screen.getByRole("button", { name: "Show password" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Show password" }));
    expect(pat).toHaveAttribute("type", "text");
    expect(
      screen.getByRole("button", { name: "Hide password" }),
    ).toBeInTheDocument();
  });

  it("keeps entered values and hides the PAT after a connection error", async () => {
    const submitPat = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "Jira reauthorization required",
        detail:
          "Jira rejected this token. Check that it is correct, has not expired and has the required permissions.",
        code: "jira_reauthorization_required",
      }),
    );
    render(<JiraConnectWizard {...wizardProps({ submitPat })} />);
    const user = userEvent.setup();
    await selectEdition(user, /jira data center/i);

    const url = screen.getByRole("textbox", { name: /base url/i });
    await user.type(url, "https://jira.example.com");
    await user.type(
      screen.getByLabelText(/^personal access token$/i),
      "secret-pat-value",
    );
    await user.click(screen.getByRole("button", { name: "Connect" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Jira rejected this token/i,
    );
    expect(url).toHaveValue("https://jira.example.com");
    expect(screen.getByLabelText(/^personal access token$/i)).toHaveValue(
      "secret-pat-value",
    );
    expect(screen.getByLabelText(/^personal access token$/i)).toHaveAttribute(
      "type",
      "password",
    );
    expect(screen.queryByText("secret-pat-value")).not.toBeInTheDocument();
  });

  it.each([
    [
      "jira_request_failed",
      502,
      "Jira is limiting requests from your account. Try again in 17 seconds. If this keeps happening, ask your Jira admin whether your account can use the REST API.",
      /limiting requests/i,
    ],
    [
      "jira_request_failed",
      502,
      "Jira took too long to respond. Try again.",
      /took too long/i,
    ],
    [
      "jira_request_failed",
      502,
      "Kernector can't reach Jira. Check the Jira URL and your VPN or network connection.",
      /can't reach Jira/i,
    ],
    [
      "jira_request_failed",
      502,
      "Jira is temporarily unavailable. Try again later.",
      /temporarily unavailable/i,
    ],
    [
      "jira_request_failed",
      502,
      "Jira returned a web page instead of API data. Check the Jira URL, or ask your Jira admin whether API access goes through SSO.",
      /web page instead of API/i,
    ],
    [
      "jira_base_url_invalid",
      409,
      "No Jira API was found at this URL. Enter the Jira base URL without `/rest`.",
      /No Jira API was found/i,
    ],
    [
      "unauthorized",
      401,
      "Authentication is required.",
      /Kernector session has expired/i,
    ],
  ])(
    "shows curated connect failure for %s: %s",
    async (code, status, detail, expected) => {
      const submitPat = vi.fn().mockRejectedValue(
        new ApiError({
          status,
          title: "Error",
          detail,
          code,
        }),
      );
      render(<JiraConnectWizard {...wizardProps({ submitPat })} />);
      const user = userEvent.setup();
      await selectEdition(user, /jira data center/i);
      await user.type(
        screen.getByRole("textbox", { name: /base url/i }),
        "https://jira.example.com",
      );
      await user.type(
        screen.getByLabelText(/^personal access token$/i),
        "pat-token",
      );
      await user.click(screen.getByRole("button", { name: "Connect" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(expected);
      expect(screen.queryByText("Authentication is required.")).not.toBeInTheDocument();
    },
  );

  it("disables Connect only while required fields are empty or the request is busy", async () => {
    let resolvePat: (value: JiraStatusResponse) => void = () => undefined;
    const submitPat = vi.fn(
      () =>
        new Promise<JiraStatusResponse>((resolve) => {
          resolvePat = resolve;
        }),
    );
    render(<JiraConnectWizard {...wizardProps({ submitPat })} />);
    const user = userEvent.setup();
    await selectEdition(user, /jira data center/i);

    const dialog = screen.getByRole("dialog", { name: /connect jira/i });
    const connect = within(dialog).getByRole("button", { name: "Connect" });
    expect(connect).toBeDisabled();

    await user.type(
      screen.getByRole("textbox", { name: /base url/i }),
      "https://jira.example.com",
    );
    expect(connect).toBeDisabled();
    await user.type(
      screen.getByLabelText(/^personal access token$/i),
      "pat-token",
    );
    expect(connect).toBeEnabled();

    await user.click(connect);
    expect(connect).toBeDisabled();
    resolvePat(connectedStatus);
    await waitFor(() => expect(submitPat).toHaveBeenCalled());
  });

  it("offers Connect with OAuth for Data Center when dcOauthReady", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    const putConfiguration = vi.fn().mockResolvedValue({
      ...emptyConfig,
      edition: "data_center",
      base_url: "https://jira.example.com",
      version: 1,
      url_provenance: "hub_admin" as const,
    });
    render(
      <JiraConnectWizard
        {...wizardProps({ putConfiguration, dcOauthReady: true })}
      />,
    );
    const user = userEvent.setup();
    await selectEdition(user, /jira data center/i);

    expect(
      screen.getByText(/oauth or a personal access token/i),
    ).toBeInTheDocument();
    const oauth = screen.getByRole("button", { name: /connect with oauth/i });
    expect(oauth).toBeDisabled();
    expect(screen.getByRole("button", { name: "Connect" })).toBeDisabled();

    await user.type(
      screen.getByRole("textbox", { name: /base url/i }),
      "https://jira.example.com",
    );
    expect(oauth).toBeEnabled();
    expect(screen.getByRole("button", { name: "Connect" })).toBeDisabled();

    await user.click(oauth);
    await waitFor(() =>
      expect(putConfiguration).toHaveBeenCalledWith(
        expect.objectContaining({
          edition: "data_center",
          jiraBaseUrl: "https://jira.example.com",
        }),
      ),
    );
    await waitFor(() =>
      expect(assign).toHaveBeenCalledWith(
        "http://api/api/v1/connectors/jira/oauth/start",
      ),
    );
    vi.unstubAllGlobals();
  });
});

describe("Jira connect modal layout regression", () => {
  it("keeps identical CSS shell dimensions across connect states", async () => {
    const css = readFileSync(
      resolve(__dirname, "../app/globals.css"),
      "utf8",
    );
    expect(css).toContain("width: min(calc(100vw - 2rem), 640px);");
    expect(css).toContain("height: min(calc(100vh - 2rem), 560px);");
    expect(css).toContain(".kern-jira-connect-body");
    expect(css).toContain("overflow-y: auto;");
    expect(css).toContain("padding: 6px 8px;");
    expect(css).not.toContain(
      ".kern-jira-connect .kern-settings-input:focus-visible",
    );
    expect(css).toMatch(
      /\.kern-jira-wizard-option input\s*\{[^}]*box-sizing:\s*border-box/,
    );
    expect(css).toMatch(
      /\.kern-jira-wizard-option\s*\{[^}]*overflow:\s*visible/,
    );

    const submitPat = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError({
          status: 409,
          title: "Jira reauthorization required",
          detail:
            "Jira rejected this token. Check that it is correct, has not expired and has the required permissions.",
          code: "jira_reauthorization_required",
        }),
      )
      .mockImplementationOnce(() => new Promise<JiraStatusResponse>(() => undefined));

    render(<JiraConnectWizard {...wizardProps({ submitPat })} />);
    const user = userEvent.setup();

    const measure = () => {
      const dialog = screen.getByRole("dialog", { name: /connect jira/i });
      return {
        className: dialog.className,
        hasHeader: Boolean(dialog.querySelector(".kern-jira-connect-header")),
        hasBody: Boolean(dialog.querySelector(".kern-jira-connect-body")),
        hasFooter: Boolean(dialog.querySelector(".kern-jira-connect-footer")),
      };
    };

    const initial = measure();
    await selectEdition(user, /jira cloud/i);
    const cloud = measure();
    await selectEdition(user, /jira data center/i);
    const dataCenter = measure();

    await user.type(
      screen.getByRole("textbox", { name: /base url/i }),
      "https://jira.example.com",
    );
    await user.type(
      screen.getByLabelText(/^personal access token$/i),
      "pat-token",
    );
    await user.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    const error = measure();

    await user.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Connect" })).toBeDisabled(),
    );
    const loading = measure();

    for (const state of [cloud, dataCenter, error, loading]) {
      expect(state).toEqual(initial);
    }
  });
});
