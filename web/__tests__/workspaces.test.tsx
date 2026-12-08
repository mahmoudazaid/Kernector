import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { WorkspacesPanel } from "@/components/workspaces/WorkspacesPanel";
import { SidebarNav } from "@/components/shell/SidebarNav";
import { ApiError } from "@/lib/api/errors";
import {
  clearAuthSession,
  setAuthSession,
} from "@/lib/auth/session-store";
import { NAV_ENTRIES } from "@/lib/navigation";
import type { WorkspaceListResponse } from "@/lib/api/workspaces";

const push = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => "/workspaces",
  useRouter: () => ({ replace: vi.fn(), push }),
}));

vi.mock("@/lib/auth/use-auth", () => ({
  useAuthOptional: () => ({
    user: { user_id: "usr_a", username: "alice" },
    signOut: vi.fn(),
  }),
}));

function asSignedIn(): void {
  setAuthSession({
    user: {
      user_id: "usr_a",
      username: "alice",
      permissions: [],
    },
    csrfToken: "csrf-token",
    preferencesStatus: "ready",
    preferences: null,
  });
}

const listFixture: WorkspaceListResponse = {
  available_actions: [],
  workspaces: [
    {
      id: "ws_a",
      name: "Acme",
      lifecycle: "active",
      role: "member",
      available_actions: ["enter_workspace"],
    },
    {
      id: "ws_solo",
      name: "Solo Admin Space",
      lifecycle: "active",
      role: "workspace_admin",
      available_actions: ["enter_workspace"],
    },
    {
      id: "ws_archived",
      name: "Archived Demo",
      lifecycle: "archived",
      role: null,
      available_actions: [],
    },
    {
      id: "ws_locked",
      name: "Locked Active",
      lifecycle: "active",
      role: null,
      available_actions: [],
    },
  ],
};

async function renderPanel(
  overrides: {
    listWorkspaces?: ReturnType<typeof vi.fn>;
    selectWorkspace?: ReturnType<typeof vi.fn>;
  } = {},
) {
  const listWorkspaces =
    overrides.listWorkspaces ?? vi.fn().mockResolvedValue(listFixture);
  const selectWorkspace = overrides.selectWorkspace ?? vi.fn();
  render(
    <WorkspacesPanel
      apiBaseUrl=""
      listWorkspaces={listWorkspaces}
      selectWorkspace={selectWorkspace}
    />,
  );
  await waitFor(() => {
    expect(screen.getByText("Acme")).toBeInTheDocument();
  });
  return { listWorkspaces, selectWorkspace };
}

describe("Workspaces navigation (#457)", () => {
  beforeEach(() => {
    clearAuthSession();
    push.mockReset();
  });

  it("includes Workspaces in primary nav for signed-in users", () => {
    asSignedIn();
    const item = NAV_ENTRIES.find((entry) => entry.href === "/workspaces");
    expect(item?.label).toBe("Workspaces");
    render(<SidebarNav open />);
    expect(
      screen.getByRole("link", { name: "Workspaces" }),
    ).toBeInTheDocument();
  });

  it("hides Workspaces nav when signed out", () => {
    clearAuthSession();
    render(<SidebarNav open />);
    expect(
      screen.queryByRole("link", { name: "Workspaces" }),
    ).not.toBeInTheDocument();
  });
});

describe("WorkspacesPanel (#457)", () => {
  beforeEach(() => {
    clearAuthSession();
    asSignedIn();
    push.mockReset();
  });

  it("shows loading then name/status/role rows without Enter controls", async () => {
    const listWorkspaces = vi.fn().mockResolvedValue(listFixture);
    render(
      <WorkspacesPanel
        apiBaseUrl=""
        listWorkspaces={listWorkspaces}
        selectWorkspace={vi.fn()}
      />,
    );
    expect(screen.getByRole("status")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Acme")).toBeInTheDocument();
    });
    expect(screen.getByRole("columnheader", { name: "Name" })).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Status" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Role" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Member")).toBeInTheDocument();
    expect(screen.getByText("Workspace admin")).toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Actions" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^enter/i }),
    ).not.toBeInTheDocument();
  });

  it("shows empty state when API returns no workspaces", async () => {
    render(
      <WorkspacesPanel
        apiBaseUrl=""
        listWorkspaces={vi.fn().mockResolvedValue({
          available_actions: [],
          workspaces: [],
        })}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText(/no workspaces/i)).toBeInTheDocument();
    });
  });

  it("shows failure state when list fails", async () => {
    render(
      <WorkspacesPanel
        apiBaseUrl=""
        listWorkspaces={vi
          .fn()
          .mockRejectedValue(
            new ApiError({
              status: 500,
              title: "Boom",
              detail: "Boom",
              code: "boom",
            }),
          )}
      />,
    );
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/could not load/i);
    });
  });

  it("filters live by workspace name case-insensitively", async () => {
    const user = userEvent.setup();
    await renderPanel();
    const search = screen.getByRole("searchbox", { name: /search workspaces/i });
    await user.type(search, "acme");
    expect(screen.getByText("Acme")).toBeInTheDocument();
    expect(screen.queryByText("Solo Admin Space")).not.toBeInTheDocument();
    expect(screen.queryByText("Archived Demo")).not.toBeInTheDocument();
  });

  it("Filter All/Active/Archived combines with search", async () => {
    const user = userEvent.setup();
    await renderPanel();

    await user.click(screen.getByRole("button", { name: /^archived/i }));
    expect(screen.getByText("Archived Demo")).toBeInTheDocument();
    expect(screen.queryByText("Acme")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /^archived/i }),
    ).toHaveAttribute("aria-pressed", "true");

    await user.click(screen.getByRole("button", { name: /^active/i }));
    expect(screen.getByText("Acme")).toBeInTheDocument();
    expect(screen.getByText("Solo Admin Space")).toBeInTheDocument();
    expect(screen.queryByText("Archived Demo")).not.toBeInTheDocument();

    await user.type(
      screen.getByRole("searchbox", { name: /search workspaces/i }),
      "solo",
    );
    expect(screen.getByText("Solo Admin Space")).toBeInTheDocument();
    expect(screen.queryByText("Acme")).not.toBeInTheDocument();
  });

  it("eligible row click and name keyboard control enter workspace", async () => {
    const user = userEvent.setup();
    const selectWorkspace = vi.fn().mockResolvedValue({ workspace_id: "ws_a" });
    await renderPanel({ selectWorkspace });

    await user.click(screen.getByRole("button", { name: "Acme" }));
    await waitFor(() => {
      expect(selectWorkspace).toHaveBeenCalledWith(
        "csrf-token",
        "ws_a",
        expect.objectContaining({ baseUrl: "" }),
      );
      expect(push).toHaveBeenCalledWith("/");
    });
  });

  it("archived and non-enter rows stay non-interactive", async () => {
    const user = userEvent.setup();
    const selectWorkspace = vi.fn();
    await renderPanel({ selectWorkspace });

    expect(
      screen.queryByRole("button", { name: "Archived Demo" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Locked Active" }),
    ).not.toBeInTheDocument();

    const archivedRow = screen.getByRole("row", { name: /archived demo/i });
    await user.click(within(archivedRow).getByText("Archived Demo"));
    expect(selectWorkspace).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  it("denied PUT stays on page and shows error", async () => {
    const user = userEvent.setup();
    const selectWorkspace = vi.fn().mockRejectedValue(
      new ApiError({
        status: 403,
        title: "Forbidden",
        detail: "Workspace membership is required.",
        code: "forbidden",
      }),
    );
    await renderPanel({ selectWorkspace });
    await user.click(screen.getByRole("button", { name: "Acme" }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/could not enter/i);
    });
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByText("Acme")).toBeInTheDocument();
  });
});

describe("WorkspacesPanel create (#583)", () => {
  beforeEach(() => {
    clearAuthSession();
    asSignedIn();
    push.mockReset();
  });

  it("hides Create when page available_actions omit create_workspace", async () => {
    await renderPanel();
    expect(
      screen.queryByRole("button", { name: /^create workspace$/i }),
    ).not.toBeInTheDocument();
  });

  it("shows Create on empty list when page action includes create_workspace", async () => {
    render(
      <WorkspacesPanel
        apiBaseUrl=""
        listWorkspaces={vi.fn().mockResolvedValue({
          available_actions: ["create_workspace"],
          workspaces: [],
        })}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText(/no workspaces/i)).toBeInTheDocument();
    });
    expect(
      screen.getByRole("button", { name: /^create workspace$/i }),
    ).toBeInTheDocument();
  });

  async function openCreateDialog(
    user: ReturnType<typeof userEvent.setup>,
    createWorkspace = vi.fn(),
    listWorkspaces = vi.fn().mockResolvedValue({
      available_actions: ["create_workspace"],
      workspaces: [],
    }),
  ): Promise<{
    createWorkspace: ReturnType<typeof vi.fn>;
    listWorkspaces: ReturnType<typeof vi.fn>;
  }> {
    render(
      <WorkspacesPanel
        apiBaseUrl=""
        listWorkspaces={listWorkspaces}
        createWorkspace={createWorkspace}
      />,
    );
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /^create workspace$/i }),
      ).toBeInTheDocument();
    });
    await user.click(
      screen.getByRole("button", { name: /^create workspace$/i }),
    );
    expect(
      screen.getByRole("heading", { name: /create workspace/i }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/^workspace name$/i)).toHaveFocus();
    return { createWorkspace, listWorkspaces };
  }

  it("shows name and address fields immediately without Advanced or Workspace ID copy", async () => {
    const user = userEvent.setup();
    await openCreateDialog(user);
    const dialog = screen.getByRole("dialog");
    expect(
      within(dialog).getByLabelText(/^workspace name$/i),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByLabelText(/^workspace address$/i),
    ).toBeInTheDocument();
    expect(within(dialog).queryByText(/^advanced$/i)).not.toBeInTheDocument();
    expect(
      within(dialog).queryByText(/workspace id/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).getByPlaceholderText("acme-team"),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText(/used in workspace links/i),
    ).toBeInTheDocument();
  });

  it("auto-generates workspace address from name and submits as workspace_id", async () => {
    const user = userEvent.setup();
    const listWorkspaces = vi
      .fn()
      .mockResolvedValueOnce({
        available_actions: ["create_workspace"],
        workspaces: [],
      })
      .mockResolvedValueOnce({
        available_actions: ["create_workspace"],
        workspaces: [
          {
            id: "new-space",
            name: "New Space",
            lifecycle: "active",
            role: null,
            available_actions: [],
          },
        ],
      });
    const createWorkspace = vi.fn().mockResolvedValue({
      id: "new-space",
      name: "New Space",
      lifecycle: "active",
      created_by_user_id: "usr_a",
    });
    await openCreateDialog(user, createWorkspace, listWorkspaces);
    await user.type(screen.getByLabelText(/^workspace name$/i), "New Space");
    expect(screen.getByLabelText(/^workspace address$/i)).toHaveValue(
      "new-space",
    );
    await user.click(screen.getByRole("button", { name: /^create$/i }));
    await waitFor(() => {
      expect(createWorkspace).toHaveBeenCalledWith(
        "csrf-token",
        { workspace_id: "new-space", name: "New Space" },
        expect.objectContaining({ baseUrl: "" }),
      );
      expect(screen.getByText("New Space")).toBeInTheDocument();
    });
    expect(listWorkspaces).toHaveBeenCalledTimes(2);
  });

  it("normalizes unicode names into a url-safe slug while preserving display name", async () => {
    const user = userEvent.setup();
    const createWorkspace = vi.fn().mockResolvedValue({
      id: "cafe-lab",
      name: "Café Lab",
      lifecycle: "active",
      created_by_user_id: "usr_a",
    });
    await openCreateDialog(user, createWorkspace);
    await user.type(screen.getByLabelText(/^workspace name$/i), "Café Lab");
    expect(screen.getByLabelText(/^workspace address$/i)).toHaveValue(
      "cafe-lab",
    );
    expect(screen.getByLabelText(/^workspace name$/i)).toHaveValue("Café Lab");
    await user.click(screen.getByRole("button", { name: /^create$/i }));
    await waitFor(() => {
      expect(createWorkspace).toHaveBeenCalledWith(
        "csrf-token",
        { workspace_id: "cafe-lab", name: "Café Lab" },
        expect.objectContaining({ baseUrl: "" }),
      );
    });
  });

  it("stops overwriting address after manual edit", async () => {
    const user = userEvent.setup();
    await openCreateDialog(user);
    await user.type(screen.getByLabelText(/^workspace name$/i), "Alpha");
    const addressInput = screen.getByLabelText(/^workspace address$/i);
    expect(addressInput).toHaveValue("alpha");
    await user.clear(addressInput);
    await user.type(addressInput, "custom-id");
    await user.clear(screen.getByLabelText(/^workspace name$/i));
    await user.type(screen.getByLabelText(/^workspace name$/i), "Beta Team");
    expect(screen.getByLabelText(/^workspace name$/i)).toHaveValue(
      "Beta Team",
    );
    expect(addressInput).toHaveValue("custom-id");
  });

  it("shows inline validation for empty generated address", async () => {
    const user = userEvent.setup();
    const createWorkspace = vi.fn();
    await openCreateDialog(user, createWorkspace);
    await user.type(screen.getByLabelText(/^workspace name$/i), "!!!");
    await user.click(screen.getByRole("button", { name: /^create$/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /workspace address is required/i,
      );
    });
    const addressInput = screen.getByLabelText(/^workspace address$/i);
    expect(addressInput).toBeInTheDocument();
    expect(addressInput).toHaveAttribute("aria-invalid", "true");
    expect(createWorkspace).not.toHaveBeenCalled();
  });

  it("shows inline validation for invalid and overlong addresses", async () => {
    const user = userEvent.setup();
    const createWorkspace = vi.fn();
    await openCreateDialog(user, createWorkspace);
    await user.type(
      screen.getByLabelText(/^workspace name$/i),
      "Valid Name",
    );
    const addressInput = screen.getByLabelText(/^workspace address$/i);
    await user.clear(addressInput);
    await user.type(addressInput, "Bad Id!");
    await user.click(screen.getByRole("button", { name: /^create$/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /lowercase letters, numbers, and hyphens only/i,
      );
    });
    expect(addressInput).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText(/^workspace name$/i)).toHaveValue(
      "Valid Name",
    );
    expect(addressInput).toHaveValue("Bad Id!");
    expect(createWorkspace).not.toHaveBeenCalled();

    // Bypass HTML maxLength so client-side overlong validation is exercised.
    fireEvent.change(addressInput, { target: { value: "a".repeat(65) } });
    await user.click(screen.getByRole("button", { name: /^create$/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /at most 64 characters/i,
      );
    });
    expect(createWorkspace).not.toHaveBeenCalled();
  });

  it("maps create conflict to inline workspace address error and preserves fields", async () => {
    const user = userEvent.setup();
    const createWorkspace = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "Conflict",
        detail: "workspace_id_taken",
        code: "conflict",
      }),
    );
    await openCreateDialog(user, createWorkspace);
    await user.type(screen.getByLabelText(/^workspace name$/i), "Dup");
    const addressInput = screen.getByLabelText(/^workspace address$/i);
    await user.clear(addressInput);
    await user.type(addressInput, "ws-dup");
    await user.click(screen.getByRole("button", { name: /^create$/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /this workspace address is already in use/i,
      );
    });
    expect(addressInput).toBeInTheDocument();
    expect(addressInput).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText(/^workspace name$/i)).toHaveValue("Dup");
    expect(addressInput).toHaveValue("ws-dup");
    expect(createWorkspace).toHaveBeenCalledWith(
      "csrf-token",
      { workspace_id: "ws-dup", name: "Dup" },
      expect.objectContaining({ baseUrl: "" }),
    );
  });

  it("closes create dialog on success even when list refetch fails", async () => {
    const user = userEvent.setup();
    const listWorkspaces = vi
      .fn()
      .mockResolvedValueOnce({
        available_actions: ["create_workspace"],
        workspaces: [],
      })
      .mockRejectedValueOnce(
        new ApiError({
          status: 500,
          title: "Server Error",
          detail: "list failed",
          code: "server_error",
        }),
      );
    const createWorkspace = vi.fn().mockResolvedValue({
      id: "new-space",
      name: "New Space",
      lifecycle: "active",
      created_by_user_id: "usr_a",
    });
    await openCreateDialog(user, createWorkspace, listWorkspaces);
    await user.type(screen.getByLabelText(/^workspace name$/i), "New Space");
    await user.click(screen.getByRole("button", { name: /^create$/i }));
    await waitFor(() => {
      expect(createWorkspace).toHaveBeenCalled();
      expect(
        screen.queryByRole("heading", { name: /create workspace/i }),
      ).not.toBeInTheDocument();
      expect(screen.getByRole("alert")).toHaveTextContent(
        /could not load workspaces/i,
      );
    });
  });
});
