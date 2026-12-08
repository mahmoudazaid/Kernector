import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  AdminUsersPanel,
  PERMISSION_CATALOG,
  permissionToggleState,
} from "@/components/admin/AdminUsersPanel";
import { SidebarNav } from "@/components/shell/SidebarNav";
import { SettingsSubnav } from "@/components/settings/SettingsSubnav";
import { ApiError } from "@/lib/api/errors";
import {
  clearAuthSession,
  setAuthSession,
} from "@/lib/auth/session-store";
import {
  canManageSystemSettings,
  canManageSystemUsers,
} from "@/lib/auth/types";
import { NAV_ENTRIES, NAV_ITEMS } from "@/lib/navigation";
import type { AdminUser } from "@/lib/api/admin-users";
import type { EffectivePermission } from "@/lib/api/system-rbac";
import * as systemRbac from "@/lib/api/system-rbac";

const webRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

vi.mock("next/navigation", () => ({
  usePathname: () => "/admin/users",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/auth/use-auth", () => ({
  useAuthOptional: () => ({
    user: { user_id: "usr_admin", username: "admin" },
    signOut: vi.fn(),
  }),
}));

function asUsersAdmin(): void {
  setAuthSession({
    user: {
      user_id: "usr_admin",
      username: "admin",
      permissions: ["system.users.manage"],
    },
    csrfToken: "csrf",
    preferencesStatus: "ready",
    preferences: null,
  });
}

const usersFixture: AdminUser[] = [
  {
    user_id: "usr_admin",
    username: "admin",
    status: "active",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  },
  {
    user_id: "usr_member",
    username: "member",
    status: "active",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  },
];

const usersWithDisabled: AdminUser[] = [
  ...usersFixture,
  {
    user_id: "usr_retired",
    username: "retired",
    status: "disabled",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-02T00:00:00Z",
  },
];

const emptyEffective: EffectivePermission[] = [];

const inheritedAudit: EffectivePermission[] = [
  {
    permission: "system.audit.read",
    sources: [
      {
        type: "fixed_role",
        id: "system_admin",
        name: "system_admin",
        scope: {},
      },
    ],
  },
];

const directAudit: EffectivePermission[] = [
  {
    permission: "system.audit.read",
    sources: [
      {
        type: "direct_grant",
        id: "direct",
        name: null,
        scope: {},
      },
    ],
  },
];

const RAW_PERMISSION_KEYS = [
  "system.audit.read",
  "system.settings.manage",
  "system.users.manage",
  "system.workspaces.manage",
  "system.workspaces.create",
] as const;

function expectNoRawPermissionKeys(scope: HTMLElement = document.body): void {
  for (const key of RAW_PERMISSION_KEYS) {
    expect(within(scope).queryByText(key)).not.toBeInTheDocument();
  }
}

describe("admin users permission helpers", () => {
  it("gates system.users.manage independently of settings", () => {
    const user = {
      user_id: "u1",
      username: "op",
      permissions: ["system.users.manage"],
    };
    expect(canManageSystemUsers(user)).toBe(true);
    expect(canManageSystemSettings(user)).toBe(false);
    expect(canManageSystemUsers(null)).toBe(false);
  });

  it("exposes friendly permission labels for catalog keys", () => {
    expect(PERMISSION_CATALOG.map((item) => item.label)).toEqual([
      "View audit log",
      "Manage system settings",
      "Manage users and access",
      "Manage workspaces",
      "Create workspaces",
    ]);
    expect(PERMISSION_CATALOG.map((item) => item.key)).toEqual([
      "system.audit.read",
      "system.settings.manage",
      "system.users.manage",
      "system.workspaces.manage",
      "system.workspaces.create",
    ]);
  });

  it("marks inherited permissions as enabled and locked with source", () => {
    const state = permissionToggleState(inheritedAudit, "system.audit.read");
    expect(state.enabled).toBe(true);
    expect(state.locked).toBe(true);
    expect(state.hasDirect).toBe(false);
    expect(state.sourceLabel).toBe(
      "Included with System administrator access",
    );
  });

  it("allows toggling direct grants only", () => {
    const state = permissionToggleState(directAudit, "system.audit.read");
    expect(state.enabled).toBe(true);
    expect(state.locked).toBe(false);
    expect(state.hasDirect).toBe(true);
  });
});

describe("Primary navigation", () => {
  beforeEach(() => {
    clearAuthSession();
  });

  it("exposes Users as a top-level nav item gated by system.users.manage", () => {
    const usersItem = NAV_ENTRIES.find((item) => item.href === "/admin/users");
    expect(usersItem).toEqual({
      label: "Users",
      href: "/admin/users",
      requiresPermission: "system.users.manage",
    });
    expect(NAV_ENTRIES.some((item) => item.label === "Administration")).toBe(
      false,
    );
    expect(NAV_ITEMS.some((item) => item.href === "/admin/roles")).toBe(false);
    expect(
      NAV_ITEMS.some((item) => item.label === "Roles & Permissions"),
    ).toBe(false);
    expect(NAV_ITEMS.some((item) => item.href === "/users")).toBe(false);
  });

  it("hides Users without system.users.manage", () => {
    setAuthSession({
      user: { user_id: "usr_1", username: "member", permissions: [] },
      csrfToken: "csrf",
      preferencesStatus: "ready",
      preferences: null,
    });
    render(<SidebarNav open />);
    expect(
      screen.queryByText("Administration"),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Roles & Permissions" }),
    ).not.toBeInTheDocument();
  });

  it("shows Users and Sign out in the primary nav with system.users.manage", () => {
    asUsersAdmin();
    render(<SidebarNav open />);
    expect(
      screen.queryByText("Administration"),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Users" })).toHaveAttribute(
      "href",
      "/admin/users",
    );
    expect(
      screen.queryByRole("link", { name: "Roles & Permissions" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Sign out" }),
    ).toBeInTheDocument();
  });

  it("does not place Users or Roles under SettingsSubnav", () => {
    asUsersAdmin();
    setAuthSession({
      user: {
        user_id: "usr_admin",
        username: "admin",
        permissions: ["system.users.manage", "system.settings.manage"],
      },
      csrfToken: "csrf",
      preferencesStatus: "ready",
      preferences: null,
    });
    render(<SettingsSubnav />);
    expect(screen.queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /Roles/i }),
    ).not.toBeInTheDocument();
  });

  it("removes roles admin route and panel modules while keeping RBAC API client", () => {
    expect(existsSync(path.join(webRoot, "app/admin/roles/page.tsx"))).toBe(
      false,
    );
    expect(
      existsSync(path.join(webRoot, "components/admin/AdminRolesPanel.tsx")),
    ).toBe(false);
    expect(existsSync(path.join(webRoot, "app/admin/users/page.tsx"))).toBe(
      true,
    );
    expect(
      "listSystemCustomRoles" in systemRbac ||
        typeof (systemRbac as { listSystemCustomRoles?: unknown })
          .listSystemCustomRoles === "function",
    ).toBe(false);
    expect(typeof systemRbac.listSystemEffectivePermissions).toBe("function");
    expect(typeof systemRbac.grantSystemPermission).toBe("function");
  });
});

describe("AdminUsersPanel", () => {
  beforeEach(() => {
    clearAuthSession();
  });

  it("centers the brand loader in the main pane while accounts load", () => {
    asUsersAdmin();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={() => new Promise(() => {})}
      />,
    );

    expect(
      screen.queryByRole("heading", { name: "User Management" }),
    ).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(/loading accounts/i);
    expect(document.querySelector('[aria-busy="true"]')).not.toBeNull();
    expect(document.querySelector(".kern-content-state")).not.toBeNull();
    expect(document.querySelectorAll(".kern-loader").length).toBe(1);
  });

  it("denies direct /admin/users access without permission", async () => {
    setAuthSession({
      user: { user_id: "usr_1", username: "member", permissions: [] },
      csrfToken: "csrf",
      preferencesStatus: "ready",
      preferences: null,
    });
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
      />,
    );
    expect(
      await screen.findByText(/System administrator access is required/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^\+ Add user$/i }),
    ).not.toBeInTheDocument();
  });

  it("keeps accounts-only layout without Roles section or System roles column", async () => {
    asUsersAdmin();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await screen.findByRole("heading", { name: "Accounts" });
    expect(
      screen.getByText(
        /Create and manage local accounts and their direct system permissions/i,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Assign roles/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Roles & Permissions/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Roles" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("roles-surface")).not.toBeInTheDocument();
    expect(screen.queryByText(/System roles/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Assigned roles/i)).not.toBeInTheDocument();

    const table = screen.getByRole("table", { name: /Accounts/i });
    expect(within(table).getByRole("columnheader", { name: "User" })).toBeInTheDocument();
    expect(
      within(table).getByRole("columnheader", { name: "Status" }),
    ).toBeInTheDocument();
    expect(
      within(table).getByRole("columnheader", { name: "Actions" }),
    ).toBeInTheDocument();
    expect(
      within(table).queryByRole("columnheader", { name: /System roles|Roles/i }),
    ).not.toBeInTheDocument();
    expectNoRawPermissionKeys();
  });

  it("shows exactly one Manage action per user row", async () => {
    asUsersAdmin();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await screen.findByRole("heading", { name: "Accounts" });
    expect(
      screen.getByRole("button", { name: /^Manage admin$/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /^Manage member$/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Disable account/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^Reactivate account/i }),
    ).not.toBeInTheDocument();
  });

  it("keeps total count separate from filtered results and empty state in tbody", async () => {
    asUsersAdmin();
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await screen.findByRole("heading", { name: "Accounts" });
    const total = screen.getByTestId("accounts-total-count");
    expect(total).toHaveTextContent("2");
    expect(total).toHaveAttribute("aria-label", "2 total accounts");
    expect(screen.getByTestId("accounts-filtered-count")).toHaveTextContent(
      "Showing 2 of 2",
    );

    const wrap = screen.getByTestId("accounts-table-wrap");
    const heightBefore = wrap.getBoundingClientRect().height;

    await user.type(screen.getByLabelText(/^Search accounts$/i), "zzz-no-match");
    expect(screen.getByTestId("accounts-filtered-count")).toHaveTextContent(
      "Showing 0 of 2",
    );
    expect(screen.getByTestId("accounts-total-count")).toHaveTextContent("2");

    const empty = screen.getByTestId("accounts-empty-state");
    expect(empty.closest("tbody")).not.toBeNull();
    expect(empty.closest("table")).toBe(
      screen.getByRole("table", { name: /Accounts/i }),
    );
    expect(wrap.getBoundingClientRect().height).toBeGreaterThanOrEqual(
      heightBefore,
    );
  });

  it("lists accounts and creates via modal", async () => {
    asUsersAdmin();
    const listUsers = vi.fn(async () => usersFixture);
    const createUser = vi.fn(async () => ({
      user_id: "usr_carol",
      username: "carol",
      status: "active" as const,
      created_at: "2026-01-02T00:00:00Z",
      updated_at: "2026-01-02T00:00:00Z",
    }));

    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={listUsers}
        createUser={createUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    expect(
      await screen.findByRole("heading", { name: "User Management" }),
    ).toBeInTheDocument();
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.getByText("member")).toBeInTheDocument();
    expect(screen.getByText(/You \/ Current account/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^\+ Add user$/i }));
    const createDialog = await screen.findByRole("dialog");
    expect(
      within(createDialog).getByRole("heading", { name: /Create user/i }),
    ).toBeInTheDocument();
    await user.type(
      within(createDialog).getByLabelText(/^Username$/i),
      "carol",
    );
    await user.type(
      within(createDialog).getByLabelText(/^Password$/i),
      "carol-password-ok",
    );
    await user.type(
      within(createDialog).getByLabelText(/Confirm password/i),
      "carol-password-ok",
    );
    await user.click(
      within(createDialog).getByRole("button", { name: /^Add$/i }),
    );
    await waitFor(() => {
      expect(createUser).toHaveBeenCalledWith(
        "csrf",
        { username: "carol", password: "carol-password-ok" },
        expect.objectContaining({ baseUrl: "" }),
      );
    });
  });

  it("shows Active Account status card with Disable account on the right", async () => {
    asUsersAdmin();
    const disableUser = vi.fn(async () => ({
      ...usersFixture[1],
      status: "disabled" as const,
    }));
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        disableUser={disableUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(dialog.className).toContain("kern-dialog-panel--admin-manage");
    expect(
      within(dialog).getByRole("tab", { name: /Account & Security/i }),
    ).toHaveAttribute("aria-selected", "true");
    expect(
      within(dialog).getByRole("heading", { name: /Account status/i }),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/^Active$/)).toBeInTheDocument();
    expect(
      within(dialog).getByText(
        /This user can sign in and use assigned access\./i,
      ),
    ).toBeInTheDocument();
    const statusCard = dialog.querySelector(".kern-admin-account-status__card");
    expect(statusCard).not.toBeNull();
    const statusRow = statusCard?.querySelector(
      ".kern-admin-account-status__row",
    );
    expect(statusRow).not.toBeNull();
    const disableButton = within(dialog).getByRole("button", {
      name: /^Disable account member$/i,
    });
    expect(statusRow).toContainElement(within(dialog).getByText(/^Active$/));
    expect(statusRow).toContainElement(disableButton);
    expect(
      statusCard?.querySelector(".kern-admin-account-status__action"),
    ).toContainElement(disableButton);
    expect(disableButton.className).toMatch(/kern-admin-account-status__disable/);
    expect(
      within(dialog).getByRole("button", { name: /^Reset password$/i }),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByText(/Assigned roles/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByText(/Account disabled/i),
    ).not.toBeInTheDocument();

    await user.click(disableButton);
    const confirm = await screen.findByRole("dialog", {
      name: /Disable this account/i,
    });
    expect(
      within(confirm).getByText(
        /ends access immediately.*sessions and MCP credentials are revoked.*will not restore/i,
      ),
    ).toBeInTheDocument();
    expect(
      within(confirm).getByRole("button", { name: /^Cancel$/i }),
    ).toHaveFocus();
    await user.click(
      within(confirm).getByRole("button", { name: /^Disable account$/i }),
    );
    await waitFor(() => {
      expect(disableUser).toHaveBeenCalledWith(
        "csrf",
        "usr_member",
        expect.objectContaining({ baseUrl: "" }),
      );
    });
    expect(
      await screen.findByTestId("admin-users-toast"),
    ).toHaveTextContent(/Account disabled/i);
    expect(
      within(dialog).queryByText(/Account disabled/i),
    ).not.toBeInTheDocument();
    expect(within(dialog).getByText(/^Inactive$/)).toBeInTheDocument();
    expect(
      within(dialog).getByText(
        /This user cannot sign in or use MCP access\./i,
      ),
    ).toBeInTheDocument();
  });

  it("blocks manage Close while disable confirmation is open", async () => {
    asUsersAdmin();
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const manageDialog = await screen.findByRole("dialog");
    const manageClose = within(manageDialog).getByRole("button", {
      name: /^Close$/i,
    });
    expect(manageClose).toBeEnabled();

    await user.click(
      within(manageDialog).getByRole("button", {
        name: /^Disable account member$/i,
      }),
    );
    const confirm = await screen.findByRole("dialog", {
      name: /Disable this account/i,
    });
    expect(manageClose).toBeDisabled();

    await user.click(manageClose);
    expect(confirm).toBeInTheDocument();
    expect(manageDialog).toBeInTheDocument();

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(
        screen.queryByRole("dialog", { name: /Disable this account/i }),
      ).not.toBeInTheDocument();
    });
    expect(manageDialog).toBeInTheDocument();
    expect(manageClose).toBeEnabled();
  });

  it("shows disabling loading state and blocks duplicate confirm submits", async () => {
    asUsersAdmin();
    let resolveDisable!: (value: AdminUser) => void;
    const disableUser = vi.fn(
      () =>
        new Promise<AdminUser>((resolve) => {
          resolveDisable = resolve;
        }),
    );
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        disableUser={disableUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const manageDialog = await screen.findByRole("dialog");
    await user.click(
      within(manageDialog).getByRole("button", {
        name: /^Disable account member$/i,
      }),
    );
    const confirm = await screen.findByRole("dialog", {
      name: /Disable this account/i,
    });
    const confirmButton = within(confirm).getByRole("button", {
      name: /^Disable account$/i,
    });
    await user.click(confirmButton);
    await waitFor(() => {
      expect(disableUser).toHaveBeenCalledTimes(1);
    });
    expect(
      within(confirm).getByRole("button", { name: /Disabling/i }),
    ).toBeDisabled();
    expect(
      within(confirm).getByRole("button", { name: /^Cancel$/i }),
    ).toBeDisabled();
    await user.click(
      within(confirm).getByRole("button", { name: /Disabling/i }),
    );
    expect(disableUser).toHaveBeenCalledTimes(1);

    resolveDisable({
      ...usersFixture[1],
      status: "disabled",
    });
    await waitFor(() => {
      expect(
        screen.queryByRole("dialog", { name: /Disable this account/i }),
      ).not.toBeInTheDocument();
    });
    expect(await screen.findByTestId("admin-users-toast")).toHaveTextContent(
      /Account disabled/i,
    );
  });

  it("cancels disable confirmation without calling the API", async () => {
    asUsersAdmin();
    const disableUser = vi.fn(async () => ({
      ...usersFixture[1],
      status: "disabled" as const,
    }));
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        disableUser={disableUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", {
        name: /^Disable account member$/i,
      }),
    );
    const confirm = await screen.findByRole("dialog", {
      name: /Disable this account/i,
    });
    await user.click(
      within(confirm).getByRole("button", { name: /^Cancel$/i }),
    );
    await waitFor(() => {
      expect(
        screen.queryByRole("dialog", { name: /Disable this account/i }),
      ).not.toBeInTheDocument();
    });
    expect(disableUser).not.toHaveBeenCalled();
    expect(within(dialog).getByText(/^Active$/)).toBeInTheDocument();
  });

  it("reactivates inactive accounts without confirmation and toasts success", async () => {
    asUsersAdmin();
    const reactivated = {
      ...usersWithDisabled[2],
      status: "active" as const,
    };
    let resolveReactivate!: (value: AdminUser) => void;
    const reactivateUser = vi.fn(
      () =>
        new Promise<AdminUser>((resolve) => {
          resolveReactivate = resolve;
        }),
    );
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersWithDisabled}
        reactivateUser={reactivateUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage retired$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/^Inactive$/)).toBeInTheDocument();
    expect(
      within(dialog).getByText(
        /This user cannot sign in or use MCP access\./i,
      ),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByRole("button", { name: /Disable account/i }),
    ).not.toBeInTheDocument();

    const statusCard = dialog.querySelector(".kern-admin-account-status__card");
    const reactivateButton = within(dialog).getByRole("button", {
      name: /^Reactivate account retired$/i,
    });
    expect(
      statusCard?.querySelector(".kern-admin-account-status__action"),
    ).toContainElement(reactivateButton);
    await user.click(reactivateButton);
    expect(
      screen.queryByRole("dialog", { name: /Reactivate account/i }),
    ).not.toBeInTheDocument();
    expect(reactivateUser).toHaveBeenCalledTimes(1);
    expect(reactivateButton).toBeDisabled();
    expect(reactivateButton).toHaveTextContent(/Reactivating/i);

    await user.click(reactivateButton);
    expect(reactivateUser).toHaveBeenCalledTimes(1);

    resolveReactivate(reactivated);
    await waitFor(() => {
      expect(reactivateUser).toHaveBeenCalledWith(
        "csrf",
        "usr_retired",
        expect.objectContaining({ baseUrl: "" }),
      );
    });
    expect(await screen.findByTestId("admin-users-toast")).toHaveTextContent(
      /Account reactivated/i,
    );
    expect(
      within(dialog).queryByText(/Account reactivated/i),
    ).not.toBeInTheDocument();
    expect(within(dialog).getByText(/^Active$/)).toBeInTheDocument();
    expect(
      within(dialog).getByText(
        /This user can sign in and use assigned access\./i,
      ),
    ).toBeInTheDocument();
  });

  it("surfaces reactivate failure feedback", async () => {
    asUsersAdmin();
    const reactivateUser = vi.fn(async () => {
      throw new ApiError({
        status: 500,
        title: "HTTP error",
        detail: "reactivate_failed",
        code: "http_500",
      });
    });
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersWithDisabled}
        reactivateUser={reactivateUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage retired$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", {
        name: /^Reactivate account retired$/i,
      }),
    );
    expect(
      await within(dialog).findByText(/reactivate_failed/i),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/^Inactive$/)).toBeInTheDocument();
  });

  it("Access tab manages direct permissions with friendly labels only", async () => {
    asUsersAdmin();
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("tab", { name: /^Access$/i }));
    expect(within(dialog).getByText("Permissions")).toBeInTheDocument();
    expect(
      within(dialog).queryByText(/Direct permissions/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).getByRole("switch", { name: "View audit log" }),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("switch", { name: "Manage system settings" }),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByText(/Assigned roles/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByText(/Create them in the Roles section/i),
    ).not.toBeInTheDocument();
    expectNoRawPermissionKeys(dialog);
  });

  it("supports keyboard tab navigation in the manage modal", async () => {
    asUsersAdmin();
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    const accountTab = within(dialog).getByRole("tab", {
      name: /Account & Security/i,
    });
    accountTab.focus();
    await user.keyboard("{ArrowRight}");
    expect(
      within(dialog).getByRole("tab", { name: /^Access$/i }),
    ).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowLeft}");
    expect(accountTab).toHaveAttribute("aria-selected", "true");
  });

  it("shows inherited permissions as locked with source label", async () => {
    asUsersAdmin();
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => inheritedAudit}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("tab", { name: /^Access$/i }));
    const auditSwitch = within(dialog).getByRole("switch", {
      name: "View audit log",
    });
    expect(auditSwitch).toHaveAttribute("aria-checked", "true");
    expect(auditSwitch).toBeDisabled();
    expect(
      within(dialog).getByTestId("perm-source-system.audit.read"),
    ).toHaveTextContent("Included with System administrator access");
    expectNoRawPermissionKeys(dialog);
  });

  it("rolls back optimistic permission toggle on API error", async () => {
    asUsersAdmin();
    const grantPermission = vi.fn(async () => {
      throw new ApiError({
        status: 500,
        title: "HTTP error",
        detail: "grant_failed",
        code: "http_500",
      });
    });
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => emptyEffective}
        grantPermission={grantPermission}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("tab", { name: /^Access$/i }));
    const auditSwitch = within(dialog).getByRole("switch", {
      name: "View audit log",
    });
    expect(auditSwitch).toHaveAttribute("aria-checked", "false");
    await user.click(auditSwitch);
    await waitFor(() => {
      expect(grantPermission).toHaveBeenCalled();
    });
    await waitFor(() => {
      expect(auditSwitch).toHaveAttribute("aria-checked", "false");
    });
    expect(
      await screen.findByText(/grant_failed|Could not grant/i),
    ).toBeInTheDocument();
  });

  it("filters accounts with All, Active, and Inactive segmented buttons", async () => {
    asUsersAdmin();
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersWithDisabled}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await screen.findByRole("heading", { name: "Accounts" });
    const filterGroup = screen.getByRole("group", { name: /Filter by status/i });
    const [allFilter, activeFilter, inactiveFilter] =
      within(filterGroup).getAllByRole("button");
    expect(allFilter).toHaveTextContent(/^All/);
    expect(activeFilter).toHaveTextContent(/^Active/);
    expect(inactiveFilter).toHaveTextContent(/^Inactive/);
    expect(allFilter).toHaveAttribute("aria-pressed", "true");

    await user.click(activeFilter);
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.queryByText("retired")).not.toBeInTheDocument();

    await user.click(inactiveFilter);
    expect(screen.queryByText("admin")).not.toBeInTheDocument();
    expect(screen.getByText("retired")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /^Manage retired$/i }),
    ).toBeInTheDocument();
  });

  it("labels the signed-in row and never offers Disable account for self", async () => {
    asUsersAdmin();
    const disableUser = vi.fn();
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        disableUser={disableUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    const adminRow = (
      await screen.findByRole("button", { name: /^Manage admin$/i })
    ).closest("tr");
    expect(adminRow).not.toBeNull();
    expect(
      within(adminRow as HTMLElement).getByText(/You \/ Current account/i),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: /^Manage admin$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).queryByRole("button", {
        name: /Disable account/i,
      }),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).getByText(/You cannot disable your own account/i),
    ).toBeInTheDocument();
    expect(disableUser).not.toHaveBeenCalled();
  });

  it("surfaces last-admin conflict when disable returns 409", async () => {
    asUsersAdmin();
    const disableUser = vi.fn(async () => {
      throw new ApiError({
        status: 409,
        title: "HTTP error",
        detail: "last_system_admin",
        code: "http_409",
      });
    });
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        disableUser={disableUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", {
        name: /^Disable account member$/i,
      }),
    );
    const confirm = await screen.findByRole("dialog", {
      name: /Disable this account/i,
    });
    await user.click(
      within(confirm).getByRole("button", { name: /^Disable account$/i }),
    );
    expect(
      await within(dialog).findByText(/last active system administrator/i),
    ).toBeInTheDocument();
  });

  it("uses full-width accounts card with stable column classes", async () => {
    asUsersAdmin();
    const { container } = render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await screen.findByRole("heading", { name: "Accounts" });
    expect(container.querySelector(".kern-admin-users")).not.toBeNull();
    expect(container.querySelector(".kern-settings--wide")).not.toBeNull();
    expect(container.querySelector(".kern-admin-accounts__col-user")).not.toBeNull();
    expect(
      container.querySelector(".kern-admin-accounts__col-actions"),
    ).not.toBeNull();
    expect(
      container.querySelector(".kern-admin-accounts__col-roles"),
    ).toBeNull();
    expect(container.querySelector(".kern-admin-accounts__tbody")).not.toBeNull();
  });

  it("locks management modal to fixed desktop dimensions in CSS", () => {
    const cssPath = path.join(webRoot, "app/globals.css");
    const css = readFileSync(cssPath, "utf8");
    expect(css).toMatch(
      /\.kern-dialog\.kern-dialog-panel--admin-manage\s*\{[\s\S]*?width:\s*min\(640px/,
    );
    expect(css).toMatch(
      /\.kern-dialog\.kern-dialog-panel--admin-manage\s*\{[\s\S]*?height:\s*min\(720px/,
    );
    expect(css).toMatch(
      /\.kern-dialog\.kern-dialog-panel--admin-manage\s*\{[\s\S]*?max-width:\s*min\(640px/,
    );
    expect(css).toMatch(
      /\.kern-dialog\.kern-dialog-panel--admin-manage\s*\{[\s\S]*?max-height:\s*min\(720px/,
    );
  });

  it("keeps management modal bounding box stable across lifecycle and tabs", async () => {
    asUsersAdmin();
    const disabledMember = {
      ...usersFixture[1],
      status: "disabled" as const,
    };
    const disableUser = vi.fn(async () => disabledMember);
    const reactivateUser = vi.fn(async () => ({
      ...disabledMember,
      status: "active" as const,
    }));
    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={async () => usersFixture}
        disableUser={disableUser}
        reactivateUser={reactivateUser}
        listEffectivePermissions={async () => emptyEffective}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /^Manage member$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(dialog.className).toContain("kern-dialog-panel--admin-manage");

    const FIXED = { width: 640, height: 720, x: 80, y: 40 };
    const measure = (node: HTMLElement) => {
      const rect = node.getBoundingClientRect();
      return { width: rect.width, height: rect.height };
    };
    Object.defineProperty(dialog, "getBoundingClientRect", {
      configurable: true,
      value: () => ({
        ...FIXED,
        top: FIXED.y,
        left: FIXED.x,
        right: FIXED.x + FIXED.width,
        bottom: FIXED.y + FIXED.height,
        toJSON() {
          return this;
        },
      }),
    });

    const before = measure(dialog);
    expect(before).toEqual({ width: 640, height: 720 });

    await user.click(
      within(dialog).getByRole("button", {
        name: /^Disable account member$/i,
      }),
    );
    const confirm = await screen.findByRole("dialog", {
      name: /Disable this account/i,
    });
    await user.click(
      within(confirm).getByRole("button", { name: /^Disable account$/i }),
    );
    expect(await screen.findByTestId("admin-users-toast")).toHaveTextContent(
      /Account disabled/i,
    );
    expect(measure(dialog)).toEqual(before);

    await user.click(
      within(dialog).getByRole("tab", { name: /^Access$/i }),
    );
    expect(
      within(dialog).getByRole("tab", { name: /^Access$/i }),
    ).toHaveAttribute("aria-selected", "true");
    expect(measure(dialog)).toEqual(before);

    await user.click(
      within(dialog).getByRole("tab", { name: /Account & Security/i }),
    );
    await user.click(
      within(dialog).getByRole("button", {
        name: /^Reactivate account member$/i,
      }),
    );
    expect(await screen.findByTestId("admin-users-toast")).toHaveTextContent(
      /Account reactivated/i,
    );
    expect(measure(dialog)).toEqual(before);

    await user.type(
      within(dialog).getByLabelText(/^New password$/i),
      "new-password-ok",
    );
    await user.type(
      within(dialog).getByLabelText(/^Confirm new password$/i),
      "mismatch",
    );
    await user.click(
      within(dialog).getByRole("button", { name: /^Reset password$/i }),
    );
    expect(
      await within(dialog).findByText(/Password confirmation does not match/i),
    ).toBeInTheDocument();
    expect(measure(dialog)).toEqual(before);
    expect(
      within(dialog).queryByText(/Account disabled|Account reactivated/i),
    ).not.toBeInTheDocument();
  });
});
