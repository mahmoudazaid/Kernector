import { describe, expect, it, vi } from "vitest";
import { apiRequest } from "@/lib/api/client";
import {
  CONNECTOR_SYNC_TIMEOUT_MS,
  disconnectJira,
  getJiraSelection,
  getJiraStatus,
  JIRA_HUB_REQUEST_TIMEOUT_MS,
  jiraOAuthStartUrl,
  listJiraProjects,
  listJiraSites,
  putJiraSelection,
  putJiraSite,
  submitJiraPat,
  syncJira,
} from "@/lib/api/connectors";

describe("Jira connectors API client", () => {
  it("builds the OAuth start URL", () => {
    expect(jiraOAuthStartUrl("http://localhost:8000/")).toBe(
      "http://localhost:8000/api/v1/connectors/jira/oauth/start",
    );
  });

  it("GETs status, sites, projects, and selection", async () => {
    const request = vi.fn().mockResolvedValue({});
    await getJiraStatus({ baseUrl: "http://api", request });
    await listJiraSites({ baseUrl: "http://api", request });
    await listJiraProjects({ baseUrl: "http://api", request, startAt: 50 });
    await getJiraSelection({ baseUrl: "http://api", request });

    const calls = request.mock.calls.map(([options]) => [options.method, options.path]);
    expect(calls).toEqual([
      ["GET", "/api/v1/connectors/jira"],
      ["GET", "/api/v1/connectors/jira/sites"],
      ["GET", "/api/v1/connectors/jira/projects?start_at=50"],
      ["GET", "/api/v1/connectors/jira/selection"],
    ]);
  });

  it("PUTs the site and project selection", async () => {
    const request = vi.fn().mockResolvedValue({});
    await putJiraSite({ baseUrl: "http://api", request, cloudId: "cloud-1" });
    await putJiraSelection({ baseUrl: "http://api", request, projectKeys: ["ENG"] });

    expect(request).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        path: "/api/v1/connectors/jira/site",
        method: "PUT",
        body: { cloud_id: "cloud-1" },
      }),
    );
    expect(request).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        path: "/api/v1/connectors/jira/selection",
        method: "PUT",
        body: { project_keys: ["ENG"] },
      }),
    );
  });

  it("POSTs sync with the long timeout and DELETEs disconnect", async () => {
    const request = vi.fn().mockResolvedValue(undefined);
    await syncJira({ baseUrl: "http://api", request });
    await disconnectJira({ baseUrl: "http://api", request });

    expect(request).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        path: "/api/v1/connectors/jira/sync",
        method: "POST",
        timeoutMs: CONNECTOR_SYNC_TIMEOUT_MS,
      }),
    );
    expect(request).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ path: "/api/v1/connectors/jira", method: "DELETE" }),
    );
  });

  it("POSTs the write-only PAT body once", async () => {
    const request = vi.fn().mockResolvedValue({ connected: true });
    await submitJiraPat({
      baseUrl: "http://api",
      request,
      pat: "secret-pat-value",
    });

    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/connectors/jira/pat",
        method: "POST",
        body: { pat: "secret-pat-value" },
        timeoutMs: JIRA_HUB_REQUEST_TIMEOUT_MS,
      }),
    );
  });

  it("defaults Hub connect and list calls above the browser 10s timeout", async () => {
    expect(JIRA_HUB_REQUEST_TIMEOUT_MS).toBeGreaterThan(10_000);
    expect(JIRA_HUB_REQUEST_TIMEOUT_MS).toBeGreaterThan(60_000);

    const request = vi.fn().mockResolvedValue({});
    await listJiraSites({ baseUrl: "http://api", request });
    await listJiraProjects({ baseUrl: "http://api", request });
    await submitJiraPat({ baseUrl: "http://api", request, pat: "x" });

    for (const [options] of request.mock.calls) {
      expect(options.timeoutMs).toBe(JIRA_HUB_REQUEST_TIMEOUT_MS);
    }
  });

  it("delivers a delayed Jira timeout problem through the real client timeout", async () => {
    const delayMs = 15_000;
    const problem = {
      type: "https://kernector.dev/problems/jira_request_failed",
      title: "Jira request failed",
      status: 502,
      detail: "Jira took too long to respond. Try again.",
      code: "jira_request_failed",
    };
    const fetchImpl: typeof fetch = (_input, init) =>
      new Promise<Response>((resolve, reject) => {
        const signal = init?.signal;
        const timer = setTimeout(() => {
          resolve(
            new Response(JSON.stringify(problem), {
              status: 502,
              headers: { "Content-Type": "application/problem+json" },
            }),
          );
        }, delayMs);
        signal?.addEventListener(
          "abort",
          () => {
            clearTimeout(timer);
            reject(signal.reason);
          },
          { once: true },
        );
      });

    vi.useFakeTimers();
    const pending = submitJiraPat({
      baseUrl: "http://api",
      pat: "secret-pat-value",
      request: (options) => apiRequest({ ...options, fetchImpl }),
    });
    const expectation = expect(pending).rejects.toMatchObject({
      code: "jira_request_failed",
      detail: "Jira took too long to respond. Try again.",
    });
    await vi.advanceTimersByTimeAsync(delayMs);
    await expectation;
    vi.useRealTimers();
  });
});
