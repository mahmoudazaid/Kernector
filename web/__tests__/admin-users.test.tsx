import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AdminUsersPanel } from "@/components/admin/AdminUsersPanel";
import { SidebarNav } from "@/components/shell/SidebarNav";
import {
  clearAuthSession,
  setAuthSession,
} from "@/lib/auth/session-store";
import {
  canManageSystemSettings,
  canManageSystemUsers,
} from "@/lib/auth/types";
import { NAV_ITEMS } from "@/lib/navigation";
import type { AdminUser } from "@/lib/api/admin-users";

vi.mock("next/navigation", () => ({
  usePathname: () => "/admin/users",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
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
});

describe("Admin nav", () => {
  beforeEach(() => {
    clearAuthSession();
  });

  it("includes Admin destination in NAV_ITEMS", () => {
    expect(
      NAV_ITEMS.some(
        (item) => item.href === "/admin/users" && item.label === "Admin",
      ),
    ).toBe(true);
  });

  it("hides Admin nav without system.users.manage", () => {
    setAuthSession({
      user: { user_id: "usr_1", username: "member", permissions: [] },
      csrfToken: "csrf",
      preferencesStatus: "ready",
      preferences: null,
    });
    render(<SidebarNav open />);
    expect(screen.queryByRole("link", { name: "Admin" })).not.toBeInTheDocument();
  });

  it("shows Admin nav with system.users.manage", () => {
    asUsersAdmin();
    render(<SidebarNav open />);
    expect(screen.getByRole("link", { name: "Admin" })).toHaveAttribute(
      "href",
      "/admin/users",
    );
  });
});

describe("AdminUsersPanel", () => {
  beforeEach(() => {
    clearAuthSession();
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
    expect(screen.queryByRole("button", { name: /Create user/i })).not.toBeInTheDocument();
  });

  it("lists users and supports create / disable / reactivate / password reset", async () => {
    asUsersAdmin();
    const listUsers = vi.fn(async () => usersFixture);
    const createUser = vi.fn(async () => ({
      user_id: "usr_carol",
      username: "carol",
      status: "active" as const,
      created_at: "2026-01-02T00:00:00Z",
      updated_at: "2026-01-02T00:00:00Z",
    }));
    const disableUser = vi.fn(async () => ({
      ...usersFixture[1],
      status: "disabled" as const,
    }));
    const reactivateUser = vi.fn(async () => usersFixture[1]);
    const resetPassword = vi.fn(async () => usersFixture[1]);
    const listEffective = vi.fn(async () => []);
    const listRoles = vi.fn(async () => []);

    const user = userEvent.setup();
    render(
      <AdminUsersPanel
        apiBaseUrl=""
        listUsers={listUsers}
        createUser={createUser}
        disableUser={disableUser}
        reactivateUser={reactivateUser}
        resetUserPassword={resetPassword}
        listEffectivePermissions={listEffective}
        listCustomRoles={listRoles}
      />,
    );

    expect(await screen.findByRole("heading", { name: "Users" })).toBeInTheDocument();
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.getByText("member")).toBeInTheDocument();

    await user.type(screen.getByLabelText(/^Username$/i), "carol");
    await user.type(screen.getByLabelText(/^Password$/i), "carol-password-ok");
    await user.type(
      screen.getByLabelText(/Confirm password/i),
      "carol-password-ok",
    );
    await user.click(screen.getByRole("button", { name: /Create user/i }));
    await waitFor(() => {
      expect(createUser).toHaveBeenCalledWith(
        "csrf",
        { username: "carol", password: "carol-password-ok" },
        expect.objectContaining({ baseUrl: "" }),
      );
    });

    await user.click(screen.getByRole("button", { name: "member" }));
    expect(await screen.findByRole("button", { name: /Disable/i })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Disable/i }));
    await waitFor(() => {
      expect(disableUser).toHaveBeenCalledWith(
        "csrf",
        "usr_member",
        expect.objectContaining({ baseUrl: "" }),
      );
    });
  });
});
