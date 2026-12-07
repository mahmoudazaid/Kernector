"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api/errors";
import {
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

type ListWorkspacesFn = typeof listWorkspacesRequest;
type SelectWorkspaceFn = typeof selectWorkspaceRequest;

export type WorkspacesPanelProps = {
  apiBaseUrl: string;
  listWorkspaces?: ListWorkspacesFn;
  selectWorkspace?: SelectWorkspaceFn;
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

export function WorkspacesPanel({
  apiBaseUrl,
  listWorkspaces = listWorkspacesRequest,
  selectWorkspace = selectWorkspaceRequest,
}: WorkspacesPanelProps) {
  const router = useRouter();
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

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setListError(null);
    void listWorkspaces({
      baseUrl: apiBaseUrl,
      signal: controller.signal,
    })
      .then((data) => {
        setPayload(data);
        setLoading(false);
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setListError(errorMessage(caught, "Could not load workspaces."));
        setLoading(false);
      });
    return () => controller.abort();
  }, [apiBaseUrl, listWorkspaces]);

  async function handleEnter(row: WorkspaceListItem): Promise<void> {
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

  const rows = payload?.workspaces ?? [];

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
              aria-label={`${rows.length} workspaces`}
            >
              {rows.length}
            </span>
          </div>
        </div>

        {rows.length === 0 ? (
          <div className="kern-workspaces-panel__empty" role="status">
            <p>No workspaces available.</p>
          </div>
        ) : (
          <div className="kern-documents-table-wrap kern-workspaces-panel__table">
            <table className="kern-documents-table" aria-label="Workspaces">
              <colgroup>
                <col className="kern-workspaces-panel__col-name" />
                <col className="kern-workspaces-panel__col-status" />
                <col className="kern-workspaces-panel__col-role" />
                <col className="kern-workspaces-panel__col-actions" />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Status</th>
                  <th scope="col">Role</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const canEnter =
                    row.available_actions.includes("enter_workspace");
                  const entering = enteringId === row.id;
                  return (
                    <tr key={row.id}>
                      <td>
                        <span className="kern-workspaces-panel__name">
                          {row.name}
                        </span>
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
                      <td className="kern-workspaces-panel__actions-cell">
                        {canEnter ? (
                          <div className="kern-workspaces-panel__action-row">
                            <Button
                              type="button"
                              disabled={entering}
                              aria-label={`Enter ${row.name}`}
                              onClick={() => void handleEnter(row)}
                            >
                              {entering ? "Entering…" : "Enter"}
                            </Button>
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </section>
  );
}
