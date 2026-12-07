import { render, screen, waitFor } from "@testing-library/react";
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
      id: "ws_archived",
      name: "Archived",
      lifecycle: "archived",
      role: null,
      available_actions: [],
    },
  ],
};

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

  it("shows loading then rows and only returned Enter control", async () => {
    const listWorkspaces = vi.fn().mockResolvedValue(listFixture);
    const selectWorkspace = vi.fn();
    render(
      <WorkspacesPanel
        apiBaseUrl=""
        listWorkspaces={listWorkspaces}
        selectWorkspace={selectWorkspace}
      />,
    );
    expect(screen.getByRole("status")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Acme")).toBeInTheDocument();
    });
    expect(
      screen.getByRole("row", { name: /archived/i }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^enter /i })).toHaveLength(1);
    expect(
      screen.queryByRole("button", { name: /create/i }),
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

  it("Enter calls PUT then navigates to Dashboard", async () => {
    const user = userEvent.setup();
    const selectWorkspace = vi.fn().mockResolvedValue({ workspace_id: "ws_a" });
    render(
      <WorkspacesPanel
        apiBaseUrl=""
        listWorkspaces={vi.fn().mockResolvedValue(listFixture)}
        selectWorkspace={selectWorkspace}
      />,
    );
    await waitFor(() => screen.getByText("Acme"));
    await user.click(screen.getByRole("button", { name: /^enter /i }));
    await waitFor(() => {
      expect(selectWorkspace).toHaveBeenCalledWith(
        "csrf-token",
        "ws_a",
        expect.objectContaining({ baseUrl: "" }),
      );
      expect(push).toHaveBeenCalledWith("/");
    });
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
    render(
      <WorkspacesPanel
        apiBaseUrl=""
        listWorkspaces={vi.fn().mockResolvedValue(listFixture)}
        selectWorkspace={selectWorkspace}
      />,
    );
    await waitFor(() => screen.getByText("Acme"));
    await user.click(screen.getByRole("button", { name: /^enter /i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/could not enter/i);
    });
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByText("Acme")).toBeInTheDocument();
  });
});
