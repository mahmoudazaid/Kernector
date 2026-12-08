/** Client-side workspace id slug helpers for Create Workspace (#583 UX). */

export const WORKSPACE_ID_MAX_LENGTH = 64;
export const WORKSPACE_ID_PATTERN = /^[A-Za-z0-9_-]+$/;

/**
 * Build a lowercase URL-safe slug from a display name.
 *
 * Unicode letters are decomposed and diacritics stripped so the display name
 * can keep accents while the id stays within ``[A-Za-z0-9_-]`` (max 64).
 */
export function slugifyWorkspaceId(name: string): string {
  const slug = name
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^[-_]+|[-_]+$/g, "");
  if (slug.length <= WORKSPACE_ID_MAX_LENGTH) {
    return slug;
  }
  return slug
    .slice(0, WORKSPACE_ID_MAX_LENGTH)
    .replace(/[-_]+$/g, "");
}

/** Return an error message when *workspaceId* fails create rules; else null. */
export function workspaceIdValidationError(
  workspaceId: string,
): string | null {
  const cleaned = workspaceId.trim();
  if (!cleaned) {
    return "Workspace id is required.";
  }
  if (
    cleaned.length > WORKSPACE_ID_MAX_LENGTH ||
    !WORKSPACE_ID_PATTERN.test(cleaned)
  ) {
    return "Use letters, numbers, hyphens, or underscores (max 64).";
  }
  return null;
}
