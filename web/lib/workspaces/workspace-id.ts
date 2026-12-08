/** Client-side workspace address (slug) helpers for Create Workspace (#583 UX). */

export const WORKSPACE_ID_MAX_LENGTH = 64;
/** Lowercase letters, numbers, and hyphens only (user-facing Workspace address). */
export const WORKSPACE_ID_PATTERN = /^[a-z0-9-]+$/;

/**
 * Build a lowercase URL-safe slug from a display name.
 *
 * Unicode letters are decomposed and diacritics stripped so the display name
 * can keep accents while the address stays within ``[a-z0-9-]`` (max 64).
 */
export function slugifyWorkspaceId(name: string): string {
  const slug = name
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-+|-+$/g, "");
  if (slug.length <= WORKSPACE_ID_MAX_LENGTH) {
    return slug;
  }
  return slug.slice(0, WORKSPACE_ID_MAX_LENGTH).replace(/-+$/g, "");
}

/** Return an error message when *workspaceId* fails create rules; else null. */
export function workspaceIdValidationError(
  workspaceId: string,
): string | null {
  const cleaned = workspaceId.trim();
  if (!cleaned) {
    return "Workspace address is required.";
  }
  if (cleaned.length > WORKSPACE_ID_MAX_LENGTH) {
    return "Workspace address must be at most 64 characters.";
  }
  if (!WORKSPACE_ID_PATTERN.test(cleaned)) {
    return "Use lowercase letters, numbers, and hyphens only.";
  }
  return null;
}
