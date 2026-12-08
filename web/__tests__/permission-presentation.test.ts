import { describe, expect, it } from "vitest";
import {
  PERMISSION_CATALOG_KEYS,
  PERMISSION_PRESENTATION,
  permissionDescription,
  permissionLabel,
  systemPermissionCatalogEntries,
} from "@/lib/auth/permission-presentation";

describe("permission presentation map", () => {
  it("covers every PERMISSION_CATALOG key with label and description", () => {
    for (const key of PERMISSION_CATALOG_KEYS) {
      const entry = PERMISSION_PRESENTATION[key];
      expect(entry, `missing presentation for ${key}`).toBeDefined();
      expect(entry.key).toBe(key);
      expect(entry.label.trim().length).toBeGreaterThan(0);
      expect(entry.description.trim().length).toBeGreaterThan(0);
      expect(entry.label).not.toBe(key);
      expect(entry.description).not.toContain(key);
    }
  });

  it("exposes the specified friendly labels", () => {
    expect(permissionLabel("system.audit.read")).toBe("View audit log");
    expect(permissionLabel("system.settings.manage")).toBe(
      "Manage system settings",
    );
    expect(permissionLabel("system.users.manage")).toBe(
      "Manage users and access",
    );
    expect(permissionLabel("system.workspaces.manage")).toBe(
      "Manage workspaces",
    );
    expect(permissionLabel("system.workspaces.create")).toBe(
      "Create workspaces",
    );
  });

  it("throws when resolving an unknown catalog key", () => {
    expect(() => permissionLabel("not.a.real.permission")).toThrow(
      /Missing permission presentation/,
    );
    expect(() => permissionDescription("not.a.real.permission")).toThrow(
      /Missing permission presentation/,
    );
  });

  it("returns system-scope entries without raw keys as labels", () => {
    const entries = systemPermissionCatalogEntries();
    expect(entries.map((item) => item.key)).toEqual([
      "system.audit.read",
      "system.settings.manage",
      "system.users.manage",
      "system.workspaces.manage",
      "system.workspaces.create",
    ]);
    for (const entry of entries) {
      expect(entry.label).not.toMatch(/^system\./);
    }
  });
});
