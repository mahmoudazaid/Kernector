"use client";

import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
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
  grantSystemPermission,
  listSystemEffectivePermissions,
  revokeSystemPermission,
  type EffectivePermission,
} from "@/lib/api/system-rbac";
import {
  systemPermissionCatalogEntries,
  type PermissionPresentation,
} from "@/lib/auth/permission-presentation";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";
import { canManageSystemUsers } from "@/lib/auth/types";
import { formatTimestamp } from "@/lib/format/timestamp";
import { LoadingState } from "@/components/states/LoadingState";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { DialogFrame } from "@/components/ui/DialogFrame";

type ListUsersFn = typeof listAdminUsers;
type CreateUserFn = typeof createAdminUser;
type DisableUserFn = typeof disableAdminUser;
type ReactivateUserFn = typeof reactivateAdminUser;
type ResetPasswordFn = typeof resetAdminUserPassword;
type ListEffectiveFn = typeof listSystemEffectivePermissions;
type GrantPermissionFn = typeof grantSystemPermission;
type RevokePermissionFn = typeof revokeSystemPermission;

export type AdminUsersPanelProps = {
  apiBaseUrl: string;
  listUsers?: ListUsersFn;
  createUser?: CreateUserFn;
  disableUser?: DisableUserFn;
  reactivateUser?: ReactivateUserFn;
  resetUserPassword?: ResetPasswordFn;
  listEffectivePermissions?: ListEffectiveFn;
  grantPermission?: GrantPermissionFn;
  revokePermission?: RevokePermissionFn;
};

type StatusFilter = "all" | "active" | "disabled";
type ManageTab = "account" | "access";

const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "active", label: "Active" },
  { value: "disabled", label: "Inactive" },
];

/** System-scope catalog entries with friendly labels (no raw keys in UI). */
export const PERMISSION_CATALOG: readonly PermissionPresentation[] =
  systemPermissionCatalogEntries();

function errorMessage(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError) {
    if (caught.detail === "cannot_disable_self") {
      return "You cannot disable your own account.";
    }
    if (caught.detail === "last_system_admin") {
      return "Cannot disable the last active system administrator.";
    }
    if (caught.detail === "username_taken") {
      return "That username is already taken.";
    }
    return caught.detail || caught.title || fallback;
  }
  if (caught instanceof Error && caught.message.trim()) {
    return caught.message;
  }
  return fallback;
}

function statusPillClass(status: AdminUser["status"]): string {
  return status === "active"
    ? "kern-source-status"
    : "kern-source-status is-muted";
}

function statusLabel(status: AdminUser["status"]): string {
  return status === "active" ? "Active" : "Inactive";
}

function statusSupportText(status: AdminUser["status"]): string {
  return status === "active"
    ? "This user can sign in and use assigned access."
    : "This user cannot sign in or use MCP access.";
}

function isSystemAdminFromEffective(effective: EffectivePermission[]): boolean {
  return effective.some((item) =>
    item.sources.some(
      (source) =>
        source.type === "fixed_role" &&
        (source.id === "system_admin" || source.name === "system_admin"),
    ),
  );
}

function inheritedSourceLabel(
  sources: EffectivePermission["sources"],
): string | null {
  const inherited = sources.filter((source) => source.type !== "direct_grant");
  if (inherited.length === 0) {
    return null;
  }
  const fromSystemAdmin = inherited.some(
    (source) =>
      source.id === "system_admin" || source.name === "system_admin",
  );
  return fromSystemAdmin
    ? "Included with System administrator access"
    : "Included with an existing assignment";
}

export type PermissionToggleState = {
  enabled: boolean;
  locked: boolean;
  hasDirect: boolean;
  sourceLabel: string | null;
};

export function permissionToggleState(
  effective: EffectivePermission[],
  permission: string,
): PermissionToggleState {
  const item = effective.find((entry) => entry.permission === permission);
  const sources = item?.sources ?? [];
  const inherited = sources.filter((source) => source.type !== "direct_grant");
  const hasDirect = sources.some((source) => source.type === "direct_grant");
  const locked = inherited.length > 0;
  return {
    enabled: sources.length > 0,
    locked,
    hasDirect,
    sourceLabel: inheritedSourceLabel(sources),
  };
}

export function AdminUsersPanel({
  apiBaseUrl,
  listUsers = listAdminUsers,
  createUser = createAdminUser,
  disableUser = disableAdminUser,
  reactivateUser = reactivateAdminUser,
  resetUserPassword = resetAdminUserPassword,
  listEffectivePermissions = listSystemEffectivePermissions,
  grantPermission = grantSystemPermission,
  revokePermission = revokeSystemPermission,
}: AdminUsersPanelProps) {
  const auth = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );
  const createTitleId = useId();
  const createDescriptionId = useId();
  const createUsernameId = useId();
  const createPasswordId = useId();
  const createConfirmId = useId();
  const searchId = useId();
  const resetPasswordId = useId();
  const resetConfirmId = useId();
  const manageTitleId = useId();
  const manageDescriptionId = useId();
  const accountTabId = useId();
  const accessTabId = useId();
  const accountPanelId = useId();
  const accessPanelId = useId();
  const createButtonRef = useRef<HTMLButtonElement>(null);
  const createUsernameRef = useRef<HTMLInputElement>(null);
  const manageTriggerRef = useRef<HTMLButtonElement | null>(null);
  const manageCloseRef = useRef<HTMLButtonElement>(null);
  const tableWrapRef = useRef<HTMLDivElement>(null);
  const accountTabRef = useRef<HTMLButtonElement>(null);
  const accessTabRef = useRef<HTMLButtonElement>(null);

  const [users, setUsers] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const toastClearRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [manageOpen, setManageOpen] = useState(false);
  const [manageTab, setManageTab] = useState<ManageTab>("account");
  const [rbacLoading, setRbacLoading] = useState(false);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [createOpen, setCreateOpen] = useState(false);
  const [disableConfirmOpen, setDisableConfirmOpen] = useState(false);
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false);
  const [lifecycleTargetId, setLifecycleTargetId] = useState<string | null>(
    null,
  );
  const [reactivating, setReactivating] = useState(false);
  const [stableTableHeight, setStableTableHeight] = useState<number | null>(
    null,
  );

  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [creating, setCreating] = useState(false);

  const [resetPassword, setResetPassword] = useState("");
  const [confirmReset, setConfirmReset] = useState("");
  const [mutating, setMutating] = useState(false);
  const [pendingPermission, setPendingPermission] = useState<string | null>(
    null,
  );

  const [effective, setEffective] = useState<EffectivePermission[]>([]);

  const currentUserId = auth.user?.user_id ?? null;
  const selected = users.find((u) => u.user_id === selectedId) ?? null;
  const lifecycleTarget =
    users.find((u) => u.user_id === lifecycleTargetId) ?? selected;
  const selectedIsSelf = Boolean(
    selected && currentUserId && selected.user_id === currentUserId,
  );
  const selectedIsSystemAdmin = isSystemAdminFromEffective(effective);
  const activeUserCount = users.filter((u) => u.status === "active").length;
  const blockLastAdminDisable =
    selectedIsSystemAdmin &&
    selected?.status === "active" &&
    activeUserCount <= 1;

  const statusCounts = useMemo(() => {
    let active = 0;
    let disabled = 0;
    for (const user of users) {
      if (user.status === "active") {
        active += 1;
      } else {
        disabled += 1;
      }
    }
    return { all: users.length, active, disabled };
  }, [users]);

  const filteredUsers = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return users.filter((user) => {
      if (statusFilter === "active" && user.status !== "active") {
        return false;
      }
      if (statusFilter === "disabled" && user.status !== "disabled") {
        return false;
      }
      if (!needle) {
        return true;
      }
      return user.username.toLowerCase().includes(needle);
    });
  }, [users, query, statusFilter]);

  async function reloadUsers(signal?: AbortSignal): Promise<AdminUser[]> {
    const next = await listUsers({ baseUrl: apiBaseUrl, signal });
    setUsers(next);
    return next;
  }

  async function reloadEffective(
    userId: string,
    signal?: AbortSignal,
  ): Promise<EffectivePermission[]> {
    const nextEffective = await listEffectivePermissions(userId, {
      baseUrl: apiBaseUrl,
      signal,
    });
    setEffective(nextEffective);
    return nextEffective;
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
    if (!manageOpen || !selectedId || !canManageSystemUsers(auth.user)) {
      return;
    }
    const controller = new AbortController();
    setRbacLoading(true);
    void reloadEffective(selectedId, controller.signal)
      .catch((caught: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(errorMessage(caught, "Could not load system grants."));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setRbacLoading(false);
        }
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [manageOpen, selectedId, apiBaseUrl, auth.user, listEffectivePermissions]);

  useEffect(() => {
    const node = tableWrapRef.current;
    if (!node || typeof ResizeObserver === "undefined") {
      return;
    }
    const measure = (): void => {
      const height = Math.round(node.getBoundingClientRect().height);
      if (height > 0) {
        setStableTableHeight((current) =>
          current == null ? height : Math.max(current, height),
        );
      }
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [loading, users.length]);

  useEffect(() => {
    return () => {
      if (toastClearRef.current) {
        clearTimeout(toastClearRef.current);
      }
    };
  }, []);

  function showToast(message: string): void {
    if (toastClearRef.current) {
      clearTimeout(toastClearRef.current);
    }
    setToast(message);
    toastClearRef.current = setTimeout(() => {
      setToast(null);
      toastClearRef.current = null;
    }, 5000);
  }

  if (!canManageSystemUsers(auth.user) || !auth.csrfToken) {
    return (
      <div className="kern-settings kern-settings--wide">
        <h1>User Management</h1>
        <p className="kern-settings-lead" role="status">
          System administrator access is required to manage local users.
        </p>
      </div>
    );
  }

  const csrf = auth.csrfToken;
  const passwordMismatchError =
    error === "Password confirmation does not match." ? error : null;
  const manageAlertError = passwordMismatchError ? null : error;

  function openManage(userId: string, trigger?: HTMLButtonElement | null): void {
    manageTriggerRef.current = trigger ?? null;
    setError(null);
    setResetPassword("");
    setConfirmReset("");
    setManageTab("account");
    setSelectedId(userId);
    setManageOpen(true);
  }

  const confirmOverlayOpen = disableConfirmOpen || resetConfirmOpen;
  const manageDismissBlocked =
    mutating || Boolean(pendingPermission) || confirmOverlayOpen;

  function closeManage(): void {
    if (manageDismissBlocked) {
      return;
    }
    setManageOpen(false);
    setSelectedId(null);
    setEffective([]);
    setResetPassword("");
    setConfirmReset("");
  }

  function onManageTabKeyDown(event: ReactKeyboardEvent<HTMLDivElement>): void {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") {
      return;
    }
    event.preventDefault();
    const next: ManageTab =
      event.key === "ArrowRight"
        ? manageTab === "account"
          ? "access"
          : "account"
        : manageTab === "access"
          ? "account"
          : "access";
    setManageTab(next);
    const focusTarget = next === "account" ? accountTabRef : accessTabRef;
    focusTarget.current?.focus();
  }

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
      setCreateOpen(false);
      await reloadUsers();
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not create user."));
    } finally {
      setCreating(false);
    }
  }

  async function beginDisable(user: AdminUser): Promise<void> {
    if (currentUserId && user.user_id === currentUserId) {
      return;
    }
    setError(null);
    setMutating(true);
    try {
      const eff = await listEffectivePermissions(user.user_id, {
        baseUrl: apiBaseUrl,
      });
      const isAdmin = isSystemAdminFromEffective(eff);
      if (isAdmin && user.status === "active" && activeUserCount <= 1) {
        setError("Cannot disable the last active system administrator.");
        return;
      }
      if (selectedId === user.user_id) {
        setEffective(eff);
      }
      setLifecycleTargetId(user.user_id);
      setDisableConfirmOpen(true);
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not prepare disable."));
    } finally {
      setMutating(false);
    }
  }

  async function confirmDisable(): Promise<void> {
    const targetId = lifecycleTargetId ?? selectedId;
    if (
      !targetId ||
      mutating ||
      (currentUserId && targetId === currentUserId)
    ) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      const updated = await disableUser(csrf, targetId, {
        baseUrl: apiBaseUrl,
      });
      setUsers((current) =>
        current.map((u) => (u.user_id === updated.user_id ? updated : u)),
      );
      setDisableConfirmOpen(false);
      setLifecycleTargetId(null);
      showToast(
        "Account disabled. Sessions and MCP credentials were revoked.",
      );
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not disable user."));
      setDisableConfirmOpen(false);
      setLifecycleTargetId(null);
    } finally {
      setMutating(false);
    }
  }

  async function handleReactivate(user: AdminUser): Promise<void> {
    if (reactivating || mutating) {
      return;
    }
    setReactivating(true);
    setMutating(true);
    setError(null);
    try {
      const updated = await reactivateUser(csrf, user.user_id, {
        baseUrl: apiBaseUrl,
      });
      setUsers((current) =>
        current.map((u) => (u.user_id === updated.user_id ? updated : u)),
      );
      showToast("Account reactivated. Sign-in is available again.");
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not reactivate user."));
    } finally {
      setReactivating(false);
      setMutating(false);
    }
  }

  function requestResetPassword(event: FormEvent): void {
    event.preventDefault();
    if (!selected) {
      return;
    }
    setError(null);
    if (resetPassword !== confirmReset) {
      setError("Password confirmation does not match.");
      return;
    }
    setResetConfirmOpen(true);
  }

  async function confirmResetPassword(): Promise<void> {
    if (!selected || mutating) {
      return;
    }
    setMutating(true);
    setError(null);
    try {
      await resetUserPassword(csrf, selected.user_id, resetPassword, {
        baseUrl: apiBaseUrl,
      });
      setResetPassword("");
      setConfirmReset("");
      setResetConfirmOpen(false);
      showToast("Password reset. Active sessions were ended.");
    } catch (caught: unknown) {
      setError(errorMessage(caught, "Could not reset password."));
      setResetConfirmOpen(false);
    } finally {
      setMutating(false);
    }
  }

  async function togglePermission(permission: string): Promise<void> {
    if (!selected) {
      return;
    }
    const state = permissionToggleState(effective, permission);
    if (state.locked || pendingPermission) {
      return;
    }
    const previous = effective;
    setPendingPermission(permission);
    setError(null);
    if (state.enabled && state.hasDirect) {
      setEffective((current) =>
        current
          .map((item) => {
            if (item.permission !== permission) {
              return item;
            }
            const sources = item.sources.filter(
              (source) => source.type !== "direct_grant",
            );
            return { ...item, sources };
          })
          .filter((item) => item.sources.length > 0),
      );
      try {
        await revokePermission(
          csrf,
          { user_id: selected.user_id, permission },
          { baseUrl: apiBaseUrl },
        );
        await reloadEffective(selected.user_id);
      } catch (caught: unknown) {
        setEffective(previous);
        setError(errorMessage(caught, "Could not revoke permission."));
      } finally {
        setPendingPermission(null);
      }
      return;
    }
    if (state.enabled) {
      setPendingPermission(null);
      return;
    }
    setEffective((current) => {
      const existing = current.find((item) => item.permission === permission);
      if (existing) {
        return current.map((item) =>
          item.permission === permission
            ? {
                ...item,
                sources: [
                  ...item.sources,
                  {
                    type: "direct_grant" as const,
                    id: "direct",
                    name: null,
                    scope: {},
                  },
                ],
              }
            : item,
        );
      }
      return [
        ...current,
        {
          permission,
          sources: [
            {
              type: "direct_grant" as const,
              id: "direct",
              name: null,
              scope: {},
            },
          ],
        },
      ];
    });
    try {
      await grantPermission(
        csrf,
        { user_id: selected.user_id, permission },
        { baseUrl: apiBaseUrl },
      );
      await reloadEffective(selected.user_id);
    } catch (caught: unknown) {
      setEffective(previous);
      setError(errorMessage(caught, "Could not grant permission."));
    } finally {
      setPendingPermission(null);
    }
  }

  const emptyMessage =
    users.length === 0
      ? "No local accounts yet."
      : "No accounts match this search.";

  if (loading) {
    return (
      <div aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading accounts" />
        </div>
      </div>
    );
  }

  return (
    <div className="kern-settings kern-settings--wide kern-admin-users">
      <header className="kern-page-heading">
        <h1>User Management</h1>
        <p className="kern-settings-lead">
          Create and manage local accounts and their direct system permissions.
        </p>
      </header>

      {!manageOpen && error ? (
        <p className="kern-settings-error" role="alert">
          {error}
        </p>
      ) : null}
      {toast ? (
        <div
          className="kern-admin-toast"
          role="status"
          aria-live="polite"
          data-testid="admin-users-toast"
        >
          {toast}
        </div>
      ) : null}

      <section
        className="kern-admin-accounts"
        aria-labelledby="admin-accounts-title"
      >
        <div className="kern-admin-accounts__toolbar">
          <div className="kern-admin-accounts__title-group">
            <h2 id="admin-accounts-title">Accounts</h2>
            <span
              className="kern-hub-tab-count"
              data-testid="accounts-total-count"
              aria-label={`${users.length} total accounts`}
            >
              {users.length}
            </span>
          </div>
          <Button
            ref={createButtonRef}
            className="kern-admin-accounts__add"
            onClick={() => {
              setError(null);
              setCreateOpen(true);
            }}
          >
            + Add user
          </Button>
        </div>

        <div className="kern-admin-accounts__filters">
          <div className="kern-hub-search-field">
            <label htmlFor={searchId}>Search accounts</label>
            <input
              id={searchId}
              className="kern-settings-input"
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search by username"
            />
          </div>
          <div
            className="kern-hub-tabs kern-admin-accounts__status-filters"
            role="group"
            aria-label="Filter by status"
            aria-labelledby="admin-status-filter-label"
          >
            <span id="admin-status-filter-label" className="visually-hidden">
              Filter by status
            </span>
            {STATUS_FILTERS.map((option) => (
              <button
                key={option.value}
                type="button"
                className="kern-hub-tab"
                aria-pressed={statusFilter === option.value}
                onClick={() => setStatusFilter(option.value)}
              >
                {option.label}
                <span className="kern-hub-tab-count">
                  {statusCounts[option.value]}
                </span>
              </button>
            ))}
          </div>
          <p
            className="kern-admin-accounts__filtered-count"
            data-testid="accounts-filtered-count"
            aria-live="polite"
          >
            Showing {filteredUsers.length} of {users.length}
          </p>
        </div>

        <div
          ref={tableWrapRef}
          className="kern-documents-table-wrap kern-admin-accounts__table"
          style={
            stableTableHeight
              ? { minHeight: `${stableTableHeight}px` }
              : undefined
          }
          data-testid="accounts-table-wrap"
        >
          <table className="kern-documents-table" aria-label="Accounts">
            <colgroup>
              <col className="kern-admin-accounts__col-user" />
              <col className="kern-admin-accounts__col-status" />
              <col className="kern-admin-accounts__col-actions" />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">User</th>
                <th scope="col">Status</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody className="kern-admin-accounts__tbody">
              {filteredUsers.length === 0 ? (
                <tr className="kern-admin-accounts__empty-row">
                  <td colSpan={3}>
                    <div
                      className="kern-admin-accounts__empty"
                      role="status"
                      data-testid="accounts-empty-state"
                    >
                      <p>{emptyMessage}</p>
                    </div>
                  </td>
                </tr>
              ) : (
                filteredUsers.map((user) => {
                  const isSelf = currentUserId === user.user_id;
                  return (
                    <tr key={user.user_id}>
                      <td>
                        <span className="kern-admin-user-cell">
                          <span className="kern-admin-user-name">
                            {user.username}
                          </span>
                          {isSelf ? (
                            <span className="kern-admin-you-badge">
                              You / Current account
                            </span>
                          ) : null}
                        </span>
                      </td>
                      <td>
                        <span
                          className={statusPillClass(user.status)}
                          data-testid={`status-${user.user_id}`}
                        >
                          {statusLabel(user.status)}
                        </span>
                      </td>
                      <td className="kern-admin-accounts__actions-cell">
                        <div className="kern-admin-accounts__action-row">
                          <Button
                            variant="secondary"
                            aria-label={`Manage ${user.username}`}
                            onClick={(event) => {
                              openManage(
                                user.user_id,
                                event.currentTarget as HTMLButtonElement,
                              );
                            }}
                          >
                            Manage
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      <DialogFrame
        open={manageOpen && Boolean(selected)}
        titleId={manageTitleId}
        descriptionId={manageDescriptionId}
        initialFocusRef={manageCloseRef}
        restoreFocusRef={manageTriggerRef}
        dismissDisabled={manageDismissBlocked}
        onDismiss={closeManage}
        panelClassName="kern-dialog-panel--ai-connection kern-dialog-panel--admin-manage"
      >
        {selected ? (
          <div
            className="kern-ai-connection kern-admin-manage"
            aria-busy={
              rbacLoading || mutating || Boolean(pendingPermission) || undefined
            }
          >
            <header className="kern-ai-connection__header">
              <div>
                <h2 id={manageTitleId} className="kern-dialog-title">
                  {selected.username}
                </h2>
                <p id={manageDescriptionId} className="kern-dialog-body">
                  Account security and direct system permissions for this local
                  user.
                </p>
              </div>
              <button
                ref={manageCloseRef}
                type="button"
                className="kern-ai-connection__close"
                aria-label="Close"
                disabled={manageDismissBlocked}
                onClick={closeManage}
              >
                ×
              </button>
            </header>

            <div
              className="kern-ai-connection__tabs"
              role="tablist"
              aria-label="User management sections"
              onKeyDown={onManageTabKeyDown}
            >
              <button
                ref={accountTabRef}
                type="button"
                className="kern-hub-tab"
                role="tab"
                id={accountTabId}
                aria-selected={manageTab === "account"}
                aria-controls={accountPanelId}
                tabIndex={manageTab === "account" ? 0 : -1}
                onClick={() => setManageTab("account")}
              >
                Account &amp; Security
              </button>
              <button
                ref={accessTabRef}
                type="button"
                className="kern-hub-tab"
                role="tab"
                id={accessTabId}
                aria-selected={manageTab === "access"}
                aria-controls={accessPanelId}
                tabIndex={manageTab === "access" ? 0 : -1}
                onClick={() => setManageTab("access")}
              >
                Access
              </button>
            </div>

            <div className="kern-ai-connection__body">
              <div
                id={accountPanelId}
                role="tabpanel"
                aria-labelledby={accountTabId}
                hidden={manageTab !== "account"}
                className="kern-ai-connection__panel"
              >
                <div className="kern-settings-stack">
                  <div
                    className="kern-admin-manage__alert"
                    aria-live="assertive"
                  >
                    {manageAlertError ? (
                      <p className="kern-settings-error" role="alert">
                        {manageAlertError}
                      </p>
                    ) : (
                      <span
                        className="kern-admin-manage__alert-spacer"
                        aria-hidden="true"
                      />
                    )}
                  </div>

                  <div className="kern-admin-user-meta">
                    <p className="kern-settings-hint">
                      Created{" "}
                      <time dateTime={selected.created_at}>
                        {formatTimestamp(selected.created_at)}
                      </time>
                    </p>
                    <p className="kern-settings-hint">
                      Updated{" "}
                      <time dateTime={selected.updated_at}>
                        {formatTimestamp(selected.updated_at)}
                      </time>
                    </p>
                  </div>

                  <section
                    className="kern-admin-account-status"
                    aria-labelledby="admin-account-status-title"
                  >
                    <h3
                      id="admin-account-status-title"
                      className="kern-admin-account-status__title"
                    >
                      Account status
                    </h3>
                    <div className="kern-admin-account-status__card">
                      <div className="kern-admin-account-status__row">
                        <span className={statusPillClass(selected.status)}>
                          {statusLabel(selected.status)}
                        </span>
                        <div className="kern-admin-account-status__action">
                          {selected.status === "active" && !selectedIsSelf ? (
                            <Button
                              variant="secondary"
                              className="kern-admin-account-status__disable"
                              disabled={mutating || blockLastAdminDisable}
                              title={
                                blockLastAdminDisable
                                  ? "Cannot disable the last active system administrator."
                                  : undefined
                              }
                              aria-label={`Disable account ${selected.username}`}
                              onClick={() => void beginDisable(selected)}
                            >
                              Disable account
                            </Button>
                          ) : null}
                          {selected.status === "disabled" ? (
                            <Button
                              variant="secondary"
                              disabled={mutating || reactivating}
                              aria-busy={reactivating || undefined}
                              aria-label={`Reactivate account ${selected.username}`}
                              onClick={() => void handleReactivate(selected)}
                            >
                              {reactivating
                                ? "Reactivating…"
                                : "Reactivate account"}
                            </Button>
                          ) : null}
                        </div>
                      </div>
                      <p className="kern-admin-account-status__hint">
                        {statusSupportText(selected.status)}
                      </p>
                    </div>
                    {blockLastAdminDisable && !selectedIsSelf ? (
                      <p className="kern-settings-hint" role="status">
                        This is the last active system administrator and cannot
                        be disabled.
                      </p>
                    ) : null}
                    {selectedIsSelf && selected.status === "active" ? (
                      <p className="kern-settings-hint" role="status">
                        You cannot disable your own account.
                      </p>
                    ) : null}
                  </section>

                  <form
                    className="kern-settings-stack kern-admin-reset-password"
                    onSubmit={requestResetPassword}
                  >
                    <fieldset className="kern-settings-fieldset">
                      <legend>Reset password</legend>
                      <div className="kern-settings-field">
                        <label htmlFor={resetPasswordId}>New password</label>
                        <input
                          id={resetPasswordId}
                          className="kern-settings-input"
                          type="password"
                          autoComplete="new-password"
                          value={resetPassword}
                          onChange={(event) =>
                            setResetPassword(event.target.value)
                          }
                          required
                        />
                      </div>
                      <div className="kern-settings-field">
                        <label htmlFor={resetConfirmId}>
                          Confirm new password
                        </label>
                        <input
                          id={resetConfirmId}
                          className="kern-settings-input"
                          type="password"
                          autoComplete="new-password"
                          value={confirmReset}
                          onChange={(event) =>
                            setConfirmReset(event.target.value)
                          }
                          required
                        />
                        <div
                          className="kern-admin-manage__field-error"
                          aria-live="polite"
                        >
                          {passwordMismatchError ? (
                            <p className="kern-settings-error" role="alert">
                              {passwordMismatchError}
                            </p>
                          ) : null}
                        </div>
                      </div>
                      <Button type="submit" disabled={mutating}>
                        {mutating ? "Resetting…" : "Reset password"}
                      </Button>
                    </fieldset>
                  </form>
                </div>
              </div>

              <div
                id={accessPanelId}
                role="tabpanel"
                aria-labelledby={accessTabId}
                hidden={manageTab !== "access"}
                className="kern-ai-connection__panel"
              >
                <div className="kern-settings-stack">
                  <fieldset className="kern-settings-fieldset">
                    <legend>Permissions</legend>
                    <p className="kern-settings-hint">
                      Toggle system permissions for this account. Permissions
                      granted elsewhere stay on and locked.
                    </p>
                    <ul className="kern-admin-perm-toggles">
                      {PERMISSION_CATALOG.map((entry) => {
                        const state = permissionToggleState(
                          effective,
                          entry.key,
                        );
                        const busy = pendingPermission === entry.key;
                        return (
                          <li
                            key={entry.key}
                            className="kern-admin-perm-toggle"
                          >
                            <div className="kern-admin-perm-toggle__copy">
                              <span className="kern-admin-perm-toggle__label">
                                {entry.label}
                              </span>
                              <span className="kern-settings-hint">
                                {entry.description}
                              </span>
                              {state.sourceLabel ? (
                                <span
                                  className="kern-admin-perm-toggle__source"
                                  data-testid={`perm-source-${entry.key}`}
                                >
                                  {state.sourceLabel}
                                </span>
                              ) : null}
                            </div>
                            <button
                              type="button"
                              className={[
                                "kern-switch",
                                state.enabled ? "is-on" : "",
                              ]
                                .filter(Boolean)
                                .join(" ")}
                              role="switch"
                              aria-checked={state.enabled}
                              aria-label={entry.label}
                              aria-disabled={state.locked || busy}
                              disabled={state.locked || busy || rbacLoading}
                              title={
                                state.locked
                                  ? (state.sourceLabel ?? undefined)
                                  : entry.description
                              }
                              onClick={() => void togglePermission(entry.key)}
                            >
                              <span
                                className="kern-switch-track"
                                aria-hidden="true"
                              >
                                <span className="kern-switch-thumb" />
                              </span>
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  </fieldset>
                </div>
              </div>
            </div>
          </div>
        ) : null}
      </DialogFrame>

      <DialogFrame
        open={createOpen}
        titleId={createTitleId}
        descriptionId={createDescriptionId}
        initialFocusRef={createUsernameRef}
        restoreFocusRef={createButtonRef}
        dismissDisabled={creating}
        onDismiss={() => {
          if (!creating) {
            setCreateOpen(false);
          }
        }}
        panelClassName="kern-dialog-panel--settings kern-dialog-panel--admin-create"
      >
        <div className="kern-admin-create" aria-busy={creating || undefined}>
          <header className="kern-ai-connection__header">
            <div>
              <h2 id={createTitleId} className="kern-dialog-title">
                Create user
              </h2>
              <p id={createDescriptionId} className="kern-dialog-body">
                Add a local account. Manage access after creation.
              </p>
            </div>
            <button
              type="button"
              className="kern-ai-connection__close"
              aria-label="Close"
              disabled={creating}
              onClick={() => {
                if (!creating) {
                  setCreateOpen(false);
                }
              }}
            >
              ×
            </button>
          </header>
          <div className="kern-admin-create__body">
            <form
              className="kern-settings-stack kern-admin-create__form"
              onSubmit={(event) => void handleCreate(event)}
            >
              <div className="kern-settings-field">
                <label htmlFor={createUsernameId}>Username</label>
                <input
                  ref={createUsernameRef}
                  id={createUsernameId}
                  className="kern-settings-input"
                  type="text"
                  name="username"
                  autoComplete="off"
                  maxLength={64}
                  value={newUsername}
                  onChange={(event) => setNewUsername(event.target.value)}
                  required
                />
              </div>
              <div className="kern-settings-field">
                <label htmlFor={createPasswordId}>Password</label>
                <input
                  id={createPasswordId}
                  className="kern-settings-input"
                  type="password"
                  name="password"
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(event) => setNewPassword(event.target.value)}
                  required
                />
              </div>
              <div className="kern-settings-field">
                <label htmlFor={createConfirmId}>Confirm password</label>
                <input
                  id={createConfirmId}
                  className="kern-settings-input"
                  type="password"
                  name="confirmPassword"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  required
                />
              </div>
              <div className="kern-dialog-actions">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={creating}
                  onClick={() => setCreateOpen(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={creating || mutating}>
                  {creating ? "Adding…" : "Add"}
                </Button>
              </div>
            </form>
          </div>
        </div>
      </DialogFrame>

      <ConfirmDialog
        open={disableConfirmOpen}
        title="Disable this account?"
        description={`Disabling ${lifecycleTarget?.username ?? "this account"} ends access immediately. All browser and API sessions and MCP credentials are revoked. Reactivating later will not restore those sessions or credentials.`}
        confirmLabel={mutating ? "Disabling…" : "Disable account"}
        tone="danger"
        busy={mutating}
        onConfirm={() => void confirmDisable()}
        onCancel={() => {
          if (mutating) {
            return;
          }
          setDisableConfirmOpen(false);
          setLifecycleTargetId(null);
        }}
      />

      <ConfirmDialog
        open={resetConfirmOpen}
        title="Reset password?"
        description={`Resetting the password for ${selected?.username ?? "this account"} ends active sessions and MCP access for that user. Confirm to continue.`}
        confirmLabel={mutating ? "Resetting…" : "Reset password"}
        tone="danger"
        busy={mutating}
        onConfirm={() => void confirmResetPassword()}
        onCancel={() => setResetConfirmOpen(false)}
      />
    </div>
  );
}
