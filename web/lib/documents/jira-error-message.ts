import { ApiError, isAbortError } from "@/lib/api/errors";

const SESSION_EXPIRED_DETAIL =
  "Your Kernector session has expired. Sign in again.";

/**
 * Safe user-facing text for Jira Hub failures.
 *
 * Uses Problem ``detail`` from the API, except ``unauthorized`` which is remapped
 * so a Kernector session expiry is not mistaken for a Jira token rejection (#669).
 */
export function jiraHubErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "unauthorized") {
      return SESSION_EXPIRED_DETAIL;
    }
    return error.detail;
  }
  if (isAbortError(error)) {
    return "The request was cancelled.";
  }
  return "The request failed. Please try again later.";
}
