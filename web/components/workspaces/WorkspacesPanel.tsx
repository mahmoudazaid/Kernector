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
      <div aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading workspaces" />
        </div>
      </div>
    );
  }

  if (listError) {
    return (
      <div className="kern-settings kern-settings--wide">
        <p className="kern-settings-error" role="alert">
          {listError.startsWith("Could not")
            ? listError
            : `Could not load workspaces. ${listError}`}
        </p>
      </div>
    );
  }

  const rows = payload?.workspaces ?? [];

  return (
    <div className="kern-settings kern-settings--wide">
      <header className="kern-page-heading">
        <h1 id="workspaces-heading">Workspaces</h1>
        <p className="kern-settings-lead">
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
      {rows.length === 0 ? (
        <p className="kern-settings-lead">No workspaces available.</p>
      ) : (
        <div className="kern-documents-table-wrap">
          <table className="kern-documents-table" aria-label="Workspaces">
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
                return (
                  <tr key={row.id}>
                    <td>{row.name}</td>
                    <td>{row.lifecycle}</td>
                    <td>{row.role ?? "—"}</td>
                    <td>
                      {canEnter ? (
                        <Button
                          type="button"
                          disabled={enteringId === row.id}
                          onClick={() => void handleEnter(row)}
                        >
                          {enteringId === row.id ? "Entering…" : "Enter"}
                        </Button>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
