import { afterEach, describe, expect, it, vi } from "vitest";
import {
  OPERATION_ID_HEADER,
  adjustSetCookieForBrowser,
  browserRequestIsHttps,
  proxyAuthApi,
  redactAuthSecrets,
} from "@/lib/server/auth-proxy";

describe("auth-proxy", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("redacts passwords, session cookies, and CSRF tokens", () => {
    const redacted = redactAuthSecrets(
      'password=super-secret {"password": "hunter2", "csrf_token": "abc"} kernector_session=opaque-session-id X-CSRF-Token: csrf-val',
    );
    expect(redacted).not.toContain("super-secret");
    expect(redacted).not.toContain("hunter2");
    expect(redacted).not.toContain("opaque-session-id");
    expect(redacted).not.toContain("csrf-val");
    expect(redacted).not.toContain('"abc"');
    expect(redacted).toContain("[REDACTED]");
  });

  it("sets Secure from x-forwarded-proto or https URL", () => {
    const httpsReq = new Request("http://localhost/api", {
      headers: { "x-forwarded-proto": "https" },
    });
    expect(browserRequestIsHttps(httpsReq)).toBe(true);
    const httpReq = new Request("http://localhost/api");
    expect(browserRequestIsHttps(httpReq)).toBe(false);
    const secureUrl = new Request("https://example.com/api");
    expect(browserRequestIsHttps(secureUrl)).toBe(true);
  });

  it("preserves cookie attributes and toggles Secure", () => {
    const raw =
      "kernector_session=abc; HttpOnly; Path=/; SameSite=Lax; Max-Age=3600";
    const secure = adjustSetCookieForBrowser(raw, { secure: true });
    expect(secure).toContain("HttpOnly");
    expect(secure).toContain("SameSite=Lax");
    expect(secure).toContain("Path=/");
    expect(secure).toMatch(/Secure/i);
    const clear = adjustSetCookieForBrowser(`${raw}; Secure`, {
      secure: false,
    });
    expect(clear).not.toMatch(/;\s*Secure/i);
  });

  it("proxies 204 logout with null body and Set-Cookie", async () => {
    const clearCookie =
      "kernector_session=; HttpOnly; Path=/; SameSite=Lax; Max-Age=0";
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        const headers = new Headers({
          "cache-control": "no-store",
        });
        headers.append("set-cookie", clearCookie);
        return new Response(null, { status: 204, headers });
      }),
    );

    const response = await proxyAuthApi(
      new Request("http://localhost:3000/api/v1/auth/logout", {
        method: "POST",
      }),
      "/api/v1/auth/logout",
      { method: "POST" },
    );

    expect(response.status).toBe(204);
    expect(response.headers.get("set-cookie")).toContain("kernector_session=");
    expect(await response.text()).toBe("");
  });

  it("clears the session cookie on /me 401", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(JSON.stringify({ detail: "Authentication is required." }), {
          status: 401,
          headers: { "content-type": "application/json" },
        });
      }),
    );

    const response = await proxyAuthApi(
      new Request("http://localhost:3000/api/v1/auth/me"),
      "/api/v1/auth/me",
      { method: "GET" },
    );

    expect(response.status).toBe(401);
    expect(response.headers.get("set-cookie")).toMatch(
      /kernector_session=.*Max-Age=0/i,
    );
  });

  it("forwards X-Kernector-Operation-Id and still drops unknown headers", async () => {
    const fetchMock = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response("{}", {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const operationId = "6c0d4a8e-2f1b-4c3d-9e5f-7a8b9c0d1e2f";

    await proxyAuthApi(
      new Request("http://localhost:3000/api/v1/connectors/github/sync", {
        method: "POST",
        headers: {
          [OPERATION_ID_HEADER]: operationId,
          "x-unrelated-client-header": "drop-me",
        },
      }),
      "/api/v1/connectors/github/sync",
      { method: "POST" },
    );

    const forwarded = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
    expect(forwarded.get(OPERATION_ID_HEADER)).toBe(operationId);
    expect(forwarded.get("x-unrelated-client-header")).toBeNull();
  });

  it("omits the operation id header when the browser did not send one", async () => {
    const fetchMock = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(null, { status: 204 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await proxyAuthApi(
      new Request("http://localhost:3000/api/v1/operations/x"),
      "/api/v1/operations/x",
      { method: "GET" },
    );

    const forwarded = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
    expect(forwarded.has(OPERATION_ID_HEADER)).toBe(false);
  });
});
