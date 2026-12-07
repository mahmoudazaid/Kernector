"use client";

import {
  useEffect,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { LoadingState } from "@/components/states/LoadingState";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api/errors";
import {
  listJiraOAuthApps,
  upsertJiraOAuthApp,
  type JiraOAuthAppCard,
  type JiraOAuthAppEdition,
  type SystemJiraOAuthApiOptions,
} from "@/lib/api/system-jira-oauth";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";
import { canManageSystemSettings } from "@/lib/auth/types";

export type JiraOAuthAppsPanelProps = {
  apiBaseUrl: string;
  listApps?: (
    options: SystemJiraOAuthApiOptions,
  ) => Promise<JiraOAuthAppCard[]>;
  upsertApp?: typeof upsertJiraOAuthApp;
};

const EDITION_LABEL: Record<JiraOAuthAppEdition, string> = {
  cloud: "Jira Cloud",
  data_center: "Jira Data Center",
};

type Draft = {
  client_id: string;
  redirect_uri: string;
  frontend_redirect: string;
  client_secret: string;
};

function draftFromCard(card: JiraOAuthAppCard | undefined): Draft {
  return {
    client_id: card?.client_id ?? "",
    redirect_uri: card?.redirect_uri ?? "",
    frontend_redirect: card?.frontend_redirect ?? "",
    client_secret: "",
  };
}

export function JiraOAuthAppsPanel({
  apiBaseUrl,
  listApps = listJiraOAuthApps,
  upsertApp = upsertJiraOAuthApp,
}: JiraOAuthAppsPanelProps) {
  const auth = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );
  const allowed = canManageSystemSettings(auth.user);
  const [cards, setCards] = useState<JiraOAuthAppCard[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<JiraOAuthAppEdition | null>(null);
  const [drafts, setDrafts] = useState<Record<JiraOAuthAppEdition, Draft>>({
    cloud: draftFromCard(undefined),
    data_center: draftFromCard(undefined),
  });

  useEffect(() => {
    if (!allowed) {
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const next = await listApps({ baseUrl: apiBaseUrl });
        if (cancelled) {
          return;
        }
        setCards(next);
        setDrafts({
          cloud: draftFromCard(next.find((c) => c.edition === "cloud")),
          data_center: draftFromCard(
            next.find((c) => c.edition === "data_center"),
          ),
        });
        setError(null);
      } catch (cause) {
        if (cancelled) {
          return;
        }
        setError(
          cause instanceof ApiError
            ? cause.message
            : "Could not load Jira OAuth application settings.",
        );
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [allowed, apiBaseUrl, listApps]);

  if (!allowed) {
    return (
      <p className="kern-muted" role="status">
        System Admin permission is required to manage Jira OAuth applications.
      </p>
    );
  }

  if (cards === null && error === null) {
    return (
      <div aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading Jira OAuth settings" />
        </div>
      </div>
    );
  }

  async function onSave(
    event: FormEvent<HTMLFormElement>,
    edition: JiraOAuthAppEdition,
  ) {
    event.preventDefault();
    const csrf = auth.csrfToken;
    if (!csrf) {
      setError("Sign in again to refresh your CSRF token.");
      return;
    }
    const draft = drafts[edition];
    setSaving(edition);
    setError(null);
    try {
      const updated = await upsertApp(
        edition,
        {
          client_id: draft.client_id,
          redirect_uri: draft.redirect_uri,
          frontend_redirect: draft.frontend_redirect,
          client_secret: draft.client_secret || undefined,
        },
        csrf,
        { baseUrl: apiBaseUrl },
      );
      setCards((prev) => {
        const rest = (prev ?? []).filter((c) => c.edition !== edition);
        return [...rest, updated].toSorted((a, b) =>
          a.edition.localeCompare(b.edition),
        );
      });
      setDrafts((prev) => ({
        ...prev,
        [edition]: { ...draftFromCard(updated), client_secret: "" },
      }));
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : "Could not save Jira OAuth application settings.",
      );
    } finally {
      setSaving(null);
    }
  }

  return (
    <div className="kern-stack">
      <header className="kern-stack kern-stack--tight">
        <h1 className="kern-page-title">Jira OAuth applications</h1>
        <p className="kern-muted">
          Deployment-scoped Atlassian app credentials for Cloud and Data Center.
          Secrets are write-only; existing secrets are kept when the secret field
          is left blank.
        </p>
      </header>
      {error ? (
        <p className="kern-form-error" role="alert">
          {error}
        </p>
      ) : null}
      {(["cloud", "data_center"] as const).map((edition) => {
        const card = cards?.find((c) => c.edition === edition);
        const draft = drafts[edition];
        return (
          <section
            key={edition}
            className="kern-stack kern-stack--tight"
            aria-labelledby={`jira-oauth-${edition}-heading`}
          >
            <h2 id={`jira-oauth-${edition}-heading`}>
              {EDITION_LABEL[edition]}
            </h2>
            <p className="kern-muted">
              Status:{" "}
              {card?.complete
                ? "Complete"
                : card?.credential_status === "active"
                  ? "Incomplete"
                  : "Not configured"}
              {card?.credential_key_hint
                ? ` · secret hint …${card.credential_key_hint}`
                : ""}
            </p>
            <form
              className="kern-stack"
              onSubmit={(event) => void onSave(event, edition)}
            >
              <label className="kern-field">
                <span>Client ID</span>
                <input
                  className="kern-input"
                  value={draft.client_id}
                  onChange={(event) =>
                    setDrafts((prev) => ({
                      ...prev,
                      [edition]: {
                        ...prev[edition],
                        client_id: event.target.value,
                      },
                    }))
                  }
                  required
                  autoComplete="off"
                />
              </label>
              <label className="kern-field">
                <span>Redirect URI</span>
                <input
                  className="kern-input"
                  value={draft.redirect_uri}
                  onChange={(event) =>
                    setDrafts((prev) => ({
                      ...prev,
                      [edition]: {
                        ...prev[edition],
                        redirect_uri: event.target.value,
                      },
                    }))
                  }
                  required
                  autoComplete="off"
                />
              </label>
              <label className="kern-field">
                <span>Frontend redirect</span>
                <input
                  className="kern-input"
                  value={draft.frontend_redirect}
                  onChange={(event) =>
                    setDrafts((prev) => ({
                      ...prev,
                      [edition]: {
                        ...prev[edition],
                        frontend_redirect: event.target.value,
                      },
                    }))
                  }
                  required
                  autoComplete="off"
                />
              </label>
              <label className="kern-field">
                <span>
                  Client secret
                  {card?.complete ? " (leave blank to keep)" : ""}
                </span>
                <input
                  className="kern-input"
                  type="password"
                  value={draft.client_secret}
                  onChange={(event) =>
                    setDrafts((prev) => ({
                      ...prev,
                      [edition]: {
                        ...prev[edition],
                        client_secret: event.target.value,
                      },
                    }))
                  }
                  autoComplete="new-password"
                  required={!card?.complete}
                />
              </label>
              <Button type="submit" disabled={saving === edition}>
                {saving === edition ? "Saving…" : "Save"}
              </Button>
            </form>
          </section>
        );
      })}
    </div>
  );
}
