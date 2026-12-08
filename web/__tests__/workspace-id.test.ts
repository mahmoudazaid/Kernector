import { describe, expect, it } from "vitest";
import {
  WORKSPACE_ID_MAX_LENGTH,
  slugifyWorkspaceId,
  workspaceIdValidationError,
} from "@/lib/workspaces/workspace-id";

describe("slugifyWorkspaceId", () => {
  it("lowercases and replaces unsafe characters with hyphens", () => {
    expect(slugifyWorkspaceId("New Space")).toBe("new-space");
    expect(slugifyWorkspaceId("Acme Team")).toBe("acme-team");
    expect(slugifyWorkspaceId("Acme__HQ!!")).toBe("acme-hq");
  });

  it("strips diacritics while keeping ascii letters", () => {
    expect(slugifyWorkspaceId("Café Lab")).toBe("cafe-lab");
  });

  it("trims leading and trailing separators and collapses hyphens", () => {
    expect(slugifyWorkspaceId("  --Hello---World--  ")).toBe("hello-world");
  });

  it("caps length at 64 without trailing separators", () => {
    const longName = `${"a".repeat(70)}-extra`;
    const slug = slugifyWorkspaceId(longName);
    expect(slug.length).toBeLessThanOrEqual(WORKSPACE_ID_MAX_LENGTH);
    expect(slug).not.toMatch(/-$/);
  });
});

describe("workspaceIdValidationError", () => {
  it("requires a non-empty address", () => {
    expect(workspaceIdValidationError("")).toMatch(/required/i);
    expect(workspaceIdValidationError("   ")).toMatch(/required/i);
  });

  it("rejects invalid characters", () => {
    expect(workspaceIdValidationError("Bad Id!")).toMatch(
      /lowercase letters, numbers, and hyphens only/i,
    );
    expect(workspaceIdValidationError("Acme_Team")).toMatch(
      /lowercase letters, numbers, and hyphens only/i,
    );
    expect(workspaceIdValidationError("AcmeTeam")).toMatch(
      /lowercase letters, numbers, and hyphens only/i,
    );
  });

  it("rejects overlong addresses", () => {
    expect(workspaceIdValidationError("a".repeat(65))).toMatch(
      /at most 64 characters/i,
    );
  });

  it("accepts valid addresses", () => {
    expect(workspaceIdValidationError("acme-team")).toBeNull();
    expect(workspaceIdValidationError("ws-new-1")).toBeNull();
  });
});
