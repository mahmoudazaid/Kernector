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

const EDITIONS = ["cloud", "data_center"] as const;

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

function oauthStatus(card: JiraOAuthAppCard | undefined): {
  label: string;
  className: string;
} {
  if (card?.complete) {
    return { label: "Complete", className: "kern-source-status" };
  }
  if (card?.credential_status === "active") {
    return {
      label: "Incomplete",
      className: "kern-source-status is-setup",
    };
  }
  return {
    label: "Not configured",
    className: "kern-source-status is-muted",
  };
}

function fieldId(edition: JiraOAuthAppEdition, field: string): string {
  return `jira-oauth-${edition}-${field}`;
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
      <div className="kern-settings">
        <h1>Jira OAuth applications</h1>
        <p className="kern-settings-lead" role="status">
          System Admin permission is required to manage Jira OAuth applications.
        </p>
      </div>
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

  function updateDraft(
    edition: JiraOAuthAppEdition,
    field: keyof Draft,
    value: string,
  ) {
    setDrafts((prev) => ({
      ...prev,
      [edition]: { ...prev[edition], [field]: value },
    }));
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
    <div className="kern-settings">
      <h1>Jira OAuth applications</h1>
      <p className="kern-settings-lead">
        Deployment-scoped Atlassian app credentials for Cloud and Data Center.
        Secrets are write-only; existing secrets are kept when the secret field
        is left blank.
      </p>
      {error ? (
        <div className="kern-settings-callout kern-settings-callout--error">
          <div role="alert">{error}</div>
        </div>
      ) : null}
      {EDITIONS.map((edition) => {
        const card = cards?.find((c) => c.edition === edition);
        const draft = drafts[edition];
        const status = oauthStatus(card);
        const clientId = fieldId(edition, "client-id");
        const redirectUri = fieldId(edition, "redirect-uri");
        const frontendRedirect = fieldId(edition, "frontend-redirect");
        const clientSecret = fieldId(edition, "client-secret");
        return (
          <fieldset
            key={edition}
            className="kern-settings-fieldset"
          >
            <legend>{EDITION_LABEL[edition]}</legend>
            <p>
              <span className={status.className}>{status.label}</span>
            </p>
            {card?.credential_key_hint ? (
              <p className="kern-settings-hint">
                Secret hint …{card.credential_key_hint}
              </p>
            ) : null}
            <form
              className="kern-settings-stack"
              onSubmit={(event) => void onSave(event, edition)}
            >
              <div className="kern-settings-field">
                <label htmlFor={clientId}>Client ID</label>
                <input
                  id={clientId}
                  className="kern-settings-input"
                  value={draft.client_id}
                  onChange={(event) =>
                    updateDraft(edition, "client_id", event.target.value)
                  }
                  required
                  autoComplete="off"
                />
              </div>
              <div className="kern-settings-field">
                <label htmlFor={redirectUri}>Redirect URI</label>
                <input
                  id={redirectUri}
                  className="kern-settings-input"
                  value={draft.redirect_uri}
                  onChange={(event) =>
                    updateDraft(edition, "redirect_uri", event.target.value)
                  }
                  required
                  autoComplete="off"
                />
              </div>
              <div className="kern-settings-field">
                <label htmlFor={frontendRedirect}>Frontend redirect</label>
                <input
                  id={frontendRedirect}
                  className="kern-settings-input"
                  value={draft.frontend_redirect}
                  onChange={(event) =>
                    updateDraft(
                      edition,
                      "frontend_redirect",
                      event.target.value,
                    )
                  }
                  required
                  autoComplete="off"
                />
              </div>
              <div className="kern-settings-field">
                <label htmlFor={clientSecret}>
                  Client secret
                  {card?.complete ? " (leave blank to keep)" : ""}
                </label>
                <input
                  id={clientSecret}
                  className="kern-settings-input"
                  type="password"
                  value={draft.client_secret}
                  onChange={(event) =>
                    updateDraft(edition, "client_secret", event.target.value)
                  }
                  autoComplete="new-password"
                  required={!card?.complete}
                />
              </div>
              <Button type="submit" disabled={saving === edition}>
                {saving === edition ? "Saving…" : "Save"}
              </Button>
            </form>
          </fieldset>
        );
      })}
    </div>
  );
}
