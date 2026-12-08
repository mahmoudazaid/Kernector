import { describe, expect, it } from "vitest";
import {
  WORKSPACE_ID_MAX_LENGTH,
  slugifyWorkspaceId,
  workspaceIdValidationError,
} from "@/lib/workspaces/workspace-id";

describe("slugifyWorkspaceId", () => {
  it("lowercases and replaces unsafe characters", () => {
    expect(slugifyWorkspaceId("New Space")).toBe("new-space");
    expect(slugifyWorkspaceId("Acme__HQ!!")).toBe("acme__hq");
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
    expect(slug).not.toMatch(/[-_]$/);
  });
});

describe("workspaceIdValidationError", () => {
  it("requires a non-empty id", () => {
    expect(workspaceIdValidationError("")).toMatch(/required/i);
    expect(workspaceIdValidationError("   ")).toMatch(/required/i);
  });

  it("rejects invalid characters and overlong ids", () => {
    expect(workspaceIdValidationError("Bad Id!")).toMatch(
      /letters, numbers, hyphens, or underscores/i,
    );
    expect(workspaceIdValidationError("a".repeat(65))).toMatch(
      /letters, numbers, hyphens, or underscores/i,
    );
  });

  it("accepts valid ids", () => {
    expect(workspaceIdValidationError("ws_new-1")).toBeNull();
  });
});
