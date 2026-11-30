import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";
import {
  createAiCredential,
  listAiCredentials,
  listAiProviders,
  testAiCredential,
} from "@/lib/api/workspace-ai-settings";

const openapi = JSON.parse(
  readFileSync(join(__dirname, "../openapi/openapi.json"), "utf8"),
) as {
  paths: Record<string, unknown>;
  components: { schemas: Record<string, { properties?: Record<string, unknown> }> };
};

describe("workspace AI settings OpenAPI alignment", () => {
  it("exports the locked AI Settings paths", () => {
    for (const path of [
      "/api/v1/workspace/ai/providers",
      "/api/v1/workspace/ai/credentials",
      "/api/v1/workspace/ai/credentials/{provider}",
      "/api/v1/workspace/ai/credentials/{provider}/rotate",
      "/api/v1/workspace/ai/credentials/{provider}/disable",
      "/api/v1/workspace/ai/credentials/{provider}/revoke",
      "/api/v1/workspace/ai/credentials/{provider}/test",
      "/api/v1/workspace/ai/profiles",
      "/api/v1/workspace/ai/profiles/{purpose}",
      "/api/v1/workspace/ai/profiles/{purpose}/disable",
    ]) {
      expect(openapi.paths[path]).toBeDefined();
    }
  });

  it("keeps credential responses metadata-only", () => {
    const props =
      openapi.components.schemas.CredentialMetadataResponse.properties ?? {};
    expect(props).toHaveProperty("key_hint");
    expect(props).toHaveProperty("status");
    expect(props).not.toHaveProperty("secret");
    expect(props).not.toHaveProperty("plaintext_secret");
    expect(props).not.toHaveProperty("ciphertext");
  });
});

describe("workspace AI settings client", () => {
  it("lists providers through the BFF path", async () => {
    const request = vi.fn().mockResolvedValue([]);
    await listAiProviders({ baseUrl: "", request });
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/workspace/ai/providers",
        method: "GET",
      }),
    );
  });

  it("sends CSRF and secret only on create", async () => {
    const request = vi.fn().mockResolvedValue({
      credential_id: "cred_1",
      workspace_id: "ws",
      provider: "openai",
      key_hint: "0001",
      status: "active",
      encryption_key_version: 1,
      created_by: "usr",
      created_at: "t0",
      updated_at: "t0",
      rotated_at: null,
    });
    await createAiCredential("openai", "super-secret-key", "csrf-1", {
      baseUrl: "",
      request,
    });
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/workspace/ai/credentials/openai",
        method: "POST",
        headers: { "X-CSRF-Token": "csrf-1" },
        body: { secret: "super-secret-key" },
      }),
    );
  });

  it("lists credentials without putting secrets in the path", async () => {
    const request = vi.fn().mockResolvedValue([]);
    await listAiCredentials({ request });
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/workspace/ai/credentials",
        method: "GET",
      }),
    );
  });

  it("tests credentials with CSRF only", async () => {
    const request = vi.fn().mockResolvedValue({ outcome: "unavailable" });
    await testAiCredential("openai", "csrf-2", { request });
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        path: "/api/v1/workspace/ai/credentials/openai/test",
        method: "POST",
        headers: { "X-CSRF-Token": "csrf-2" },
      }),
    );
  });
});
