"use client";

import {
  useEffect,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { ApiError } from "@/lib/api/errors";
import {
  createAdminUser,
  disableAdminUser,
  listAdminUsers,
  reactivateAdminUser,
  resetAdminUserPassword,
  type AdminUser,
} from "@/lib/api/admin-users";
import {
  assignSystemCustomRole,
  createSystemCustomRole,
  grantSystemPermission,
  listSystemCustomRoles,
  listSystemEffectivePermissions,
  revokeSystemPermission,
  unassignSystemCustomRole,
  SYSTEM_PERMISSION_OPTIONS,
  type EffectivePermission,
  type SystemCustomRole,
} from "@/lib/api/system-rbac";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";
import { canManageSystemUsers } from "@/lib/auth/types";
import { LoadingState } from "@/components/states/LoadingState";

type ListUsersFn = typeof listAdminUsers;
type CreateUserFn = typeof createAdminUser;
type DisableUserFn = typeof disableAdminUser;
type ReactivateUserFn = typeof reactivateAdminUser;
type ResetPasswordFn = typeof resetAdminUserPassword;
type ListRolesFn = typeof listSystemCustomRoles;
type ListEffectiveFn = typeof listSystemEffectivePermissions;
type CreateRoleFn = typeof createSystemCustomRole;
type AssignRoleFn = typeof assignSystemCustomRole;
type UnassignRoleFn = typeof unassignSystemCustomRole;
type GrantPermissionFn = typeof grantSystemPermission;
type RevokePermissionFn = typeof revokeSystemPermission;

export type AdminUsersPanelProps = {
  apiBaseUrl: string;
  listUsers?: ListUsersFn;
  createUser?: CreateUserFn;
  disableUser?: DisableUserFn;
  reactivateUser?: ReactivateUserFn;
  resetUserPassword?: ResetPasswordFn;
  listCustomRoles?: ListRolesFn;
  listEffectivePermissions?: ListEffectiveFn;
  createCustomRole?: CreateRoleFn;
  assignCustomRole?: AssignRoleFn;
  unassignCustomRole?: UnassignRoleFn;
  grantPermission?: GrantPermissionFn;
  revokePermission?: RevokePermissionFn;
};

function errorMessage(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError) {
    return caught.detail || caught.title || fallback;
  }
  if (caught instanceof Error && caught.message.trim()) {
    return caught.message;
  }
  return fallback;
}

export function AdminUsersPanel({
  apiBaseUrl,
  listUsers = listAdminUsers,
  createUser = createAdminUser,
  disableUser = disableAdminUser,
  reactivateUser = reactivateAdminUser,
  resetUserPassword = resetAdminUserPassword,
  listCustomRoles = listSystemCustomRoles,
  listEffectivePermissions = listSystemEffectivePermissions,
  createCustomRole = createSystemCustomRole,
  assignCustomRole = assignSystemCustomRole,
  unassignCustomRole = unassignSystemCustomRole,
  grantPermission = grantSystemPermission,
  revokePermission = revokeSystemPermission,
}: AdminUsersPanelProps) {
  const auth = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );

  const [users, setUsers] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [creating, setCreating] = useState(false);

  const [resetPassword, setResetPassword] = useState("");
  const [confirmReset, setConfirmReset] = useState("");
  const [mutating, setMutating] = useState(false);

  const [roles, setRoles] = useState<SystemCustomRole[]>([]);
  const [effective, setEffective] = useState<EffectivePermission[]>([]);
  const [roleName, setRoleName] = useState("");
  const [rolePermission, setRolePermission] = useState<string>(
    SYSTEM_PERMISSION_OPTIONS[0],
  );
  const [grantPermissionId, setGrantPermissionId] = useState<string>(
    SYSTEM_PERMISSION_OPTIONS[0],
  );
  const [assignRoleId, setAssignRoleId] = useState("");

  const selected = users.find((u) => u.user_id === selectedId) ?? null;

  async function reloadUsers(signal?: AbortSignal): Promise<AdminUser[]> {
    const next = await listUsers({ baseUrl: apiBaseUrl, signal });
    setUsers(next);
    return next;
  }

  async function reloadRbac(userId: string, signal?: AbortSignal): Promise<void> {
    const [nextRoles, nextEffective] = await Promise.all([
      listCustomRoles({ baseUrl: apiBaseUrl, signal }),
      listEffectivePermissions(userId, { baseUrl: apiBaseUrl, signal }),
    ]);
    setRoles(nextRoles);
    setEffective(nextEffective);
    if (nextRoles.length > 0 && !assignRoleId) {
      setAssignRoleId(nextRoles[0].role_id);
    }
  }

  useEffect(() => {
    if (!canManageSystemUsers(auth.user) || !auth.csrfToken) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    void reloadUsers(controller.signal)
      .catch((caught: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(errorMessage(caught, "Could not load users."));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- injectables stable in tests/prod
  }, [apiBaseUrl, auth.user, auth.csrfToken, listUsers]);

  useEffect(() => {
    if (!selectedId || !canManageSystemUsers(auth.user)) {
      setEffective([]);
      return;
    }
    const controller = new AbortController();
    void reloadRbac(selectedId, controller.signal).catch((caught: unknown) => {
      if (controller.signal.aborted) {
        return;
      }
      setError(errorMessage(caught, "Could not load system grants."));
    });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, apiBaseUrl, auth.user, listCustomRoles, listEffectivePermissions]);

  if (!canManageSystemUsers(auth.user) || !auth.csrfToken) {
    return (
      <div className="kern-settings">
        <h1>Users</h1>
        <p className="kern-settings-lead" role="status">
          System administrator access is required to manage local users.
        </p>
      </div>
    );
  }

  const csrf = auth.csrfToken;

  async function handleCreate(event: FormEvent): Promise<void> {
    event.preventDefault();
    setError(null);
    if (newPassword !== confirmPassword) {
      setError("Password confirmation does not match.");
      return;
    }
    setCreating(true);
    try {
      await createUser(
        csrf,
        { username: newUsername, password: newPassword },
        { baseUrl: apiBaseUrl },
      );
      setNewUsername("");
      setNewPassword("");
      setConfirmPassword("");
      await reloadUsers();
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not create user."));
    } finally {
      setCreating(false);
    }
  }

  async function handleDisable(): Promise<void> {
    if (!selected) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      const updated = await disableUser(csrf, selected.user_id, {
        baseUrl: apiBaseUrl,
      });
      setUsers((current) =>
        current.map((u) => (u.user_id === updated.user_id ? updated : u)),
      );
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not disable user."));
    } finally {
      setMutating(false);
    }
  }

  async function handleReactivate(): Promise<void> {
    if (!selected) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      const updated = await reactivateUser(csrf, selected.user_id, {
        baseUrl: apiBaseUrl,
      });
      setUsers((current) =>
        current.map((u) => (u.user_id === updated.user_id ? updated : u)),
      );
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not reactivate user."));
    } finally {
      setMutating(false);
    }
  }

  async function handleResetPassword(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (!selected) {
      return;
    }
    setError(null);
    if (resetPassword !== confirmReset) {
      setError("Password confirmation does not match.");
      return;
    }
    setMutating(true);
    try {
      await resetUserPassword(csrf, selected.user_id, resetPassword, {
        baseUrl: apiBaseUrl,
      });
      setResetPassword("");
      setConfirmReset("");
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not reset password."));
    } finally {
      setMutating(false);
    }
  }

  async function handleCreateRole(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (!selected) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      const role = await createCustomRole(
        csrf,
        { name: roleName.trim(), permissions: [rolePermission] },
        { baseUrl: apiBaseUrl },
      );
      setRoleName("");
      setRoles((current) => [...current, role]);
      setAssignRoleId(role.role_id);
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not create custom role."));
    } finally {
      setMutating(false);
    }
  }

  async function handleAssignRole(): Promise<void> {
    if (!selected || !assignRoleId) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      await assignCustomRole(csrf, assignRoleId, selected.user_id, {
        baseUrl: apiBaseUrl,
      });
      await reloadRbac(selected.user_id);
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not assign role."));
    } finally {
      setMutating(false);
    }
  }

  async function handleUnassignRole(roleId: string): Promise<void> {
    if (!selected) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      await unassignCustomRole(csrf, roleId, selected.user_id, {
        baseUrl: apiBaseUrl,
      });
      await reloadRbac(selected.user_id);
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not unassign role."));
    } finally {
      setMutating(false);
    }
  }

  async function handleGrant(): Promise<void> {
    if (!selected) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      await grantPermission(
        csrf,
        { user_id: selected.user_id, permission: grantPermissionId },
        { baseUrl: apiBaseUrl },
      );
      await reloadRbac(selected.user_id);
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not grant permission."));
    } finally {
      setMutating(false);
    }
  }

  async function handleRevoke(permission: string): Promise<void> {
    if (!selected) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      await revokePermission(
        csrf,
        { user_id: selected.user_id, permission },
        { baseUrl: apiBaseUrl },
      );
      await reloadRbac(selected.user_id);
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not revoke permission."));
    } finally {
      setMutating(false);
    }
  }

  if (loading) {
    return (
      <div aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading users" />
        </div>
      </div>
    );
  }

  return (
    <div className="kern-settings">
      <h1>Users</h1>
      <p className="kern-settings-lead">
        Create and manage local accounts. Disable cuts sessions and MCP access
        immediately. System roles and grants are edited here; workspace
        membership stays in workspace settings.
      </p>

      {error ? (
        <p className="kern-settings-error" role="alert">
          {error}
        </p>
      ) : null}

      <section aria-labelledby="admin-create-user">
        <h2 id="admin-create-user">Create user</h2>
        <form className="kern-settings-form" onSubmit={(e) => void handleCreate(e)}>
          <label>
            Username
            <input
              type="text"
              name="username"
              autoComplete="off"
              value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              required
            />
          </label>
          <label>
            Password
            <input
              type="password"
              name="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
            />
          </label>
          <label>
            Confirm password
            <input
              type="password"
              name="confirmPassword"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
            />
          </label>
          <button type="submit" disabled={creating || mutating}>
            {creating ? "Creating…" : "Create user"}
          </button>
        </form>
      </section>

      <section aria-labelledby="admin-user-list">
        <h2 id="admin-user-list">Accounts</h2>
        <ul className="kern-admin-user-list">
          {users.map((user) => (
            <li key={user.user_id}>
              <button
                type="button"
                className={
                  selectedId === user.user_id
                    ? "kern-admin-user is-selected"
                    : "kern-admin-user"
                }
                onClick={() => setSelectedId(user.user_id)}
              >
                {user.username}
              </button>
              <span className="kern-source-status">{user.status}</span>
            </li>
          ))}
        </ul>
      </section>

      {selected ? (
        <section aria-labelledby="admin-user-detail">
          <h2 id="admin-user-detail">{selected.username}</h2>
          <p>
            Status: <strong>{selected.status}</strong>
          </p>
          <div className="kern-settings-actions">
            {selected.status === "active" ? (
              <button
                type="button"
                disabled={mutating}
                onClick={() => void handleDisable()}
              >
                Disable
              </button>
            ) : (
              <button
                type="button"
                disabled={mutating}
                onClick={() => void handleReactivate()}
              >
                Reactivate
              </button>
            )}
          </div>

          <form
            className="kern-settings-form"
            onSubmit={(e) => void handleResetPassword(e)}
          >
            <h3>Reset password</h3>
            <label>
              New password
              <input
                type="password"
                autoComplete="new-password"
                value={resetPassword}
                onChange={(e) => setResetPassword(e.target.value)}
                required
              />
            </label>
            <label>
              Confirm new password
              <input
                type="password"
                autoComplete="new-password"
                value={confirmReset}
                onChange={(e) => setConfirmReset(e.target.value)}
                required
              />
            </label>
            <button type="submit" disabled={mutating}>
              Reset password
            </button>
          </form>

          <div className="kern-admin-rbac">
            <h3>System permissions</h3>
            {effective.length === 0 ? (
              <p>No effective system permissions loaded for this user.</p>
            ) : (
              <ul>
                {effective.map((item) => (
                  <li key={item.permission}>
                    <code>{item.permission}</code>
                    {item.sources.some((s) => s.type === "direct_grant") ? (
                      <button
                        type="button"
                        disabled={mutating}
                        onClick={() => void handleRevoke(item.permission)}
                      >
                        Revoke grant
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            <div className="kern-settings-actions">
              <label>
                Grant permission
                <select
                  value={grantPermissionId}
                  onChange={(e) => setGrantPermissionId(e.target.value)}
                >
                  {SYSTEM_PERMISSION_OPTIONS.map((permission) => (
                    <option key={permission} value={permission}>
                      {permission}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                disabled={mutating}
                onClick={() => void handleGrant()}
              >
                Grant
              </button>
            </div>

            <h3>Custom roles</h3>
            <form
              className="kern-settings-form"
              onSubmit={(e) => void handleCreateRole(e)}
            >
              <label>
                Role name
                <input
                  type="text"
                  value={roleName}
                  onChange={(e) => setRoleName(e.target.value)}
                  required
                />
              </label>
              <label>
                Permission
                <select
                  value={rolePermission}
                  onChange={(e) => setRolePermission(e.target.value)}
                >
                  {SYSTEM_PERMISSION_OPTIONS.map((permission) => (
                    <option key={permission} value={permission}>
                      {permission}
                    </option>
                  ))}
                </select>
              </label>
              <button type="submit" disabled={mutating}>
                Create role
              </button>
            </form>
            {roles.length > 0 ? (
              <div className="kern-settings-actions">
                <label>
                  Assign role
                  <select
                    value={assignRoleId}
                    onChange={(e) => setAssignRoleId(e.target.value)}
                  >
                    {roles.map((role) => (
                      <option key={role.role_id} value={role.role_id}>
                        {role.name}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  disabled={mutating || !assignRoleId}
                  onClick={() => void handleAssignRole()}
                >
                  Assign
                </button>
              </div>
            ) : null}
            <ul>
              {roles.map((role) => (
                <li key={role.role_id}>
                  {role.name}{" "}
                  <code>{role.permissions.join(", ")}</code>
                  <button
                    type="button"
                    disabled={mutating}
                    onClick={() => void handleUnassignRole(role.role_id)}
                  >
                    Unassign
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}
    </div>
  );
}
