"use client";

import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api/errors";
import {
  createWorkspace as createWorkspaceRequest,
  listWorkspaces as listWorkspacesRequest,
  selectWorkspace as selectWorkspaceRequest,
  type WorkspaceListItem,
  type WorkspaceListResponse,
} from "@/lib/api/workspaces";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";
import { LoadingState } from "@/components/states/LoadingState";
import { Button } from "@/components/ui/Button";
import { DialogFrame } from "@/components/ui/DialogFrame";
import {
  slugifyWorkspaceId,
  workspaceIdValidationError,
} from "@/lib/workspaces/workspace-id";

type ListWorkspacesFn = typeof listWorkspacesRequest;
type SelectWorkspaceFn = typeof selectWorkspaceRequest;
type CreateWorkspaceFn = typeof createWorkspaceRequest;

export type WorkspacesPanelProps = {
  apiBaseUrl: string;
  listWorkspaces?: ListWorkspacesFn;
  selectWorkspace?: SelectWorkspaceFn;
  createWorkspace?: CreateWorkspaceFn;
};

type LifecycleFilter = "all" | "active" | "archived";

const LIFECYCLE_FILTERS: { value: LifecycleFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "active", label: "Active" },
  { value: "archived", label: "Archived" },
];

function errorMessage(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError) {
    return caught.detail || caught.title || fallback;
  }
  if (caught instanceof Error && caught.message.trim()) {
    return caught.message;
  }
  return fallback;
}

function createErrorMessage(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status === 409) {
      return "Workspace id is already taken.";
    }
    if (caught.status === 403) {
      return "You do not have permission to create workspaces.";
    }
    if (caught.status === 422) {
      return caught.detail || "Check the workspace id and name, then try again.";
    }
  }
  return errorMessage(caught, "Could not create workspace.");
}

function lifecyclePillClass(lifecycle: WorkspaceListItem["lifecycle"]): string {
  return lifecycle === "active"
    ? "kern-source-status"
    : "kern-source-status is-muted";
}

function lifecycleLabel(lifecycle: WorkspaceListItem["lifecycle"]): string {
  if (lifecycle === "active") return "Active";
  if (lifecycle === "archived") return "Archived";
  return lifecycle;
}

function roleLabel(role: string | null): string {
  if (!role) return "—";
  if (role === "workspace_admin") return "Workspace admin";
  if (role === "member") return "Member";
  return role;
}

function canEnterWorkspace(row: WorkspaceListItem): boolean {
  return row.available_actions.includes("enter_workspace");
}

function matchesLifecycleFilter(
  row: WorkspaceListItem,
  filter: LifecycleFilter,
): boolean {
  if (filter === "all") return true;
  if (filter === "active") return row.lifecycle === "active";
  return row.lifecycle === "archived";
}

function matchesSearch(row: WorkspaceListItem, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return row.name.toLowerCase().includes(needle);
}

export function WorkspacesPanel({
  apiBaseUrl,
  listWorkspaces = listWorkspacesRequest,
  selectWorkspace = selectWorkspaceRequest,
  createWorkspace = createWorkspaceRequest,
}: WorkspacesPanelProps) {
  const router = useRouter();
  const searchId = useId();
  const createTitleId = useId();
  const createDescriptionId = useId();
  const createWorkspaceIdFieldId = useId();
  const createWorkspaceIdHintId = useId();
  const createWorkspaceIdErrorId = useId();
  const createNameFieldId = useId();
  const createNameErrorId = useId();
  const createFormErrorId = useId();
  const createButtonRef = useRef<HTMLButtonElement>(null);
  const createNameRef = useRef<HTMLInputElement>(null);
  const session = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );
  const [loading, setLoading] = useState(true);
  const [payload, setPayload] = useState<WorkspaceListResponse | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [enterError, setEnterError] = useState<string | null>(null);
  const [enteringId, setEnteringId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [lifecycleFilter, setLifecycleFilter] =
    useState<LifecycleFilter>("all");
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const [workspaceIdError, setWorkspaceIdError] = useState<string | null>(
    null,
  );
  const [newWorkspaceId, setNewWorkspaceId] = useState("");
  const [newName, setNewName] = useState("");
  const [workspaceIdManual, setWorkspaceIdManual] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  async function reloadList(signal?: AbortSignal): Promise<void> {
    const data = await listWorkspaces({
      baseUrl: apiBaseUrl,
      signal,
    });
    if (signal?.aborted) {
      return;
    }
    setPayload(data);
  }

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setListError(null);
    void reloadList(controller.signal)
      .then(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setListError(errorMessage(caught, "Could not load workspaces."));
        setLoading(false);
      });
    return () => controller.abort();
    // Intentionally load once per apiBaseUrl / listWorkspaces identity.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiBaseUrl, listWorkspaces]);

  const rows = payload?.workspaces ?? [];
  const canCreate =
    (payload?.available_actions ?? []).includes("create_workspace") &&
    Boolean(session.csrfToken);

  const statusCounts = useMemo(() => {
    let active = 0;
    let archived = 0;
    for (const row of rows) {
      if (row.lifecycle === "active") {
        active += 1;
      } else if (row.lifecycle === "archived") {
        archived += 1;
      }
    }
    return { all: rows.length, active, archived };
  }, [rows]);

  const filteredRows = useMemo(
    () =>
      rows.filter(
        (row) =>
          matchesLifecycleFilter(row, lifecycleFilter) &&
          matchesSearch(row, query),
      ),
    [rows, lifecycleFilter, query],
  );

  async function handleEnter(row: WorkspaceListItem): Promise<void> {
    if (!canEnterWorkspace(row) || enteringId) {
      return;
    }
    const csrf = session.csrfToken;
    if (!csrf) {
      setEnterError("Could not enter workspace. Sign in again.");
      return;
    }
    setEnterError(null);
    setEnteringId(row.id);
    try {
      await selectWorkspace(csrf, row.id, { baseUrl: apiBaseUrl });
      router.push("/");
    } catch (caught) {
      setEnterError(errorMessage(caught, "Could not enter workspace."));
    } finally {
      setEnteringId(null);
    }
  }

  function resetCreateForm(): void {
    setCreateError(null);
    setNameError(null);
    setWorkspaceIdError(null);
    setNewWorkspaceId("");
    setNewName("");
    setWorkspaceIdManual(false);
    setAdvancedOpen(false);
  }

  function openCreateDialog(): void {
    resetCreateForm();
    setCreateOpen(true);
  }

  function handleNameChange(value: string): void {
    setNewName(value);
    setNameError(null);
    setCreateError(null);
    if (!workspaceIdManual) {
      setNewWorkspaceId(slugifyWorkspaceId(value));
      setWorkspaceIdError(null);
    }
  }

  function handleWorkspaceIdChange(value: string): void {
    setWorkspaceIdManual(true);
    setNewWorkspaceId(value);
    setWorkspaceIdError(null);
    setCreateError(null);
  }

  async function handleCreate(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (creating) {
      return;
    }
    const csrf = session.csrfToken;
    if (!csrf) {
      setCreateError("Could not create workspace. Sign in again.");
      return;
    }

    const trimmedName = newName.trim();
    const trimmedId = newWorkspaceId.trim();
    let nextNameError: string | null = null;
    if (!trimmedName) {
      nextNameError = "Name is required.";
    }
    const nextIdError = workspaceIdValidationError(trimmedId);
    setNameError(nextNameError);
    setWorkspaceIdError(nextIdError);
    setCreateError(null);
    if (nextIdError) {
      setAdvancedOpen(true);
    }
    if (nextNameError || nextIdError) {
      return;
    }

    setCreating(true);
    try {
      await createWorkspace(
        csrf,
        { workspace_id: trimmedId, name: trimmedName },
        { baseUrl: apiBaseUrl },
      );
      setCreateOpen(false);
      resetCreateForm();
      try {
        await reloadList();
      } catch (refetchCaught) {
        setListError(
          errorMessage(refetchCaught, "Could not load workspaces."),
        );
      }
    } catch (caught) {
      const message = createErrorMessage(caught);
      setCreateError(message);
      if (caught instanceof ApiError && caught.status === 409) {
        setWorkspaceIdError(message);
        setAdvancedOpen(true);
      }
    } finally {
      setCreating(false);
    }
  }

  if (loading) {
    return (
      <section className="kern-documents kern-workspaces" aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading workspaces" />
        </div>
      </section>
    );
  }

  if (listError) {
    return (
      <section className="kern-documents kern-workspaces">
        <header className="kern-hub-head">
          <h1 id="workspaces-heading">Workspaces</h1>
        </header>
        <p className="kern-settings-error" role="alert">
          {listError.startsWith("Could not")
            ? listError
            : `Could not load workspaces. ${listError}`}
        </p>
      </section>
    );
  }

  const emptyMessage =
    rows.length === 0
      ? "No workspaces available."
      : "No workspaces match this search and filter.";

  return (
    <section className="kern-documents kern-workspaces">
      <header className="kern-hub-head">
        <h1 id="workspaces-heading">Workspaces</h1>
        <p className="kern-documents-lead">
          Workspaces you can see. Enter uses your active membership; listing
          alone does not grant access.
        </p>
      </header>

      {enterError ? (
        <p className="kern-settings-error" role="alert">
          {enterError.startsWith("Could not enter")
            ? enterError
            : `Could not enter workspace. ${enterError}`}
        </p>
      ) : null}

      <section
        className="kern-workspaces-panel"
        aria-labelledby="workspaces-list-title"
      >
        <div className="kern-workspaces-panel__toolbar">
          <div className="kern-workspaces-panel__title-group">
            <h2 id="workspaces-list-title">Available workspaces</h2>
            <span
              className="kern-hub-tab-count"
              aria-label={`${rows.length} total workspaces`}
            >
              {rows.length}
            </span>
          </div>
          {canCreate ? (
            <Button
              ref={createButtonRef}
              type="button"
              onClick={openCreateDialog}
            >
              Create workspace
            </Button>
          ) : null}
        </div>

        <div className="kern-workspaces-panel__filters">
          <div className="kern-hub-search-field">
            <label htmlFor={searchId}>Search workspaces</label>
            <input
              id={searchId}
              className="kern-settings-input"
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search by name"
            />
          </div>
          <div
            className="kern-hub-tabs kern-workspaces-panel__status-filters"
            role="group"
            aria-label="Filter by status"
            aria-labelledby="workspaces-status-filter-label"
          >
            <span
              id="workspaces-status-filter-label"
              className="visually-hidden"
            >
              Filter by status
            </span>
            {LIFECYCLE_FILTERS.map((option) => (
              <button
                key={option.value}
                type="button"
                className="kern-hub-tab"
                aria-pressed={lifecycleFilter === option.value}
                onClick={() => setLifecycleFilter(option.value)}
              >
                {option.label}
                <span className="kern-hub-tab-count">
                  {statusCounts[option.value]}
                </span>
              </button>
            ))}
          </div>
          <p
            className="kern-workspaces-panel__filtered-count"
            aria-live="polite"
          >
            Showing {filteredRows.length} of {rows.length}
          </p>
        </div>

        {filteredRows.length === 0 ? (
          <div className="kern-workspaces-panel__empty" role="status">
            <p>{emptyMessage}</p>
          </div>
        ) : (
          <div className="kern-documents-table-wrap kern-workspaces-panel__table">
            <table className="kern-documents-table" aria-label="Workspaces">
              <colgroup>
                <col className="kern-workspaces-panel__col-name" />
                <col className="kern-workspaces-panel__col-status" />
                <col className="kern-workspaces-panel__col-role" />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Status</th>
                  <th scope="col">Role</th>
                </tr>
              </thead>
              <tbody>
                {filteredRows.map((row) => {
                  const canEnter = canEnterWorkspace(row);
                  const entering = enteringId === row.id;
                  return (
                    <tr
                      key={row.id}
                      className={
                        canEnter
                          ? "kern-documents-row--inspectable"
                          : undefined
                      }
                      aria-busy={entering || undefined}
                      onClick={() => {
                        if (canEnter) {
                          void handleEnter(row);
                        }
                      }}
                    >
                      <td>
                        {canEnter ? (
                          <button
                            type="button"
                            className="kern-documents-row-button"
                            disabled={entering}
                            aria-label={row.name}
                            onClick={(event) => {
                              event.stopPropagation();
                              void handleEnter(row);
                            }}
                          >
                            <span className="kern-workspaces-panel__name">
                              {row.name}
                            </span>
                          </button>
                        ) : (
                          <span className="kern-workspaces-panel__name">
                            {row.name}
                          </span>
                        )}
                      </td>
                      <td>
                        <span className={lifecyclePillClass(row.lifecycle)}>
                          {lifecycleLabel(row.lifecycle)}
                        </span>
                      </td>
                      <td>
                        <span className="kern-workspaces-panel__role">
                          {roleLabel(row.role)}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <DialogFrame
        open={createOpen}
        titleId={createTitleId}
        descriptionId={createDescriptionId}
        initialFocusRef={createNameRef}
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
                Create workspace
              </h2>
              <p id={createDescriptionId} className="kern-dialog-body">
                Enter a display name. A workspace id is generated for you and
                can be adjusted under Advanced. Creating does not add you as a
                member.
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
              noValidate
            >
              <div className="kern-settings-field">
                <label htmlFor={createNameFieldId}>Name</label>
                <input
                  ref={createNameRef}
                  id={createNameFieldId}
                  className="kern-settings-input"
                  type="text"
                  name="name"
                  autoComplete="off"
                  maxLength={128}
                  value={newName}
                  onChange={(event) => handleNameChange(event.target.value)}
                  aria-invalid={nameError ? true : undefined}
                  aria-describedby={
                    nameError ? createNameErrorId : undefined
                  }
                  required
                />
                {nameError ? (
                  <p
                    id={createNameErrorId}
                    className="kern-settings-error"
                    role="alert"
                  >
                    {nameError}
                  </p>
                ) : null}
              </div>
              <details
                className="kern-settings-field"
                open={advancedOpen}
                onToggle={(event) => {
                  setAdvancedOpen(event.currentTarget.open);
                }}
              >
                <summary>Advanced</summary>
                <div className="kern-settings-field">
                  <label htmlFor={createWorkspaceIdFieldId}>Workspace id</label>
                  <p
                    id={createWorkspaceIdHintId}
                    className="kern-dialog-body"
                  >
                    Lowercase letters, numbers, hyphens, or underscores (max
                    64). Generated from the name until you edit it.
                  </p>
                  <input
                    id={createWorkspaceIdFieldId}
                    className="kern-settings-input"
                    type="text"
                    name="workspace_id"
                    autoComplete="off"
                    maxLength={64}
                    value={newWorkspaceId}
                    onChange={(event) =>
                      handleWorkspaceIdChange(event.target.value)
                    }
                    aria-invalid={workspaceIdError ? true : undefined}
                    aria-describedby={
                      workspaceIdError
                        ? `${createWorkspaceIdHintId} ${createWorkspaceIdErrorId}`
                        : createWorkspaceIdHintId
                    }
                    required
                  />
                  {workspaceIdError ? (
                    <p
                      id={createWorkspaceIdErrorId}
                      className="kern-settings-error"
                      role="alert"
                    >
                      {workspaceIdError}
                    </p>
                  ) : null}
                </div>
              </details>
              {createError && !workspaceIdError ? (
                <p
                  id={createFormErrorId}
                  className="kern-settings-error"
                  role="alert"
                >
                  {createError}
                </p>
              ) : null}
              <div className="kern-dialog-actions">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={creating}
                  onClick={() => setCreateOpen(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={creating}>
                  {creating ? "Creating…" : "Create"}
                </Button>
              </div>
            </form>
          </div>
        </div>
      </DialogFrame>
    </section>
  );
}
