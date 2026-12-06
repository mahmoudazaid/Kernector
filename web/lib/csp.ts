import { loadPublicEnv } from "@/lib/env";

const publicEnv = loadPublicEnv();
export const API_ORIGIN = new URL(publicEnv.NEXT_PUBLIC_API_BASE_URL).origin;

export type CspScriptSrc =
  | `'self' 'unsafe-inline'`
  | `'self' 'nonce-${string}'`
  | `'self' 'nonce-${string}' 'unsafe-eval'`;

/**
 * Next.js dev bundles use eval-source-map (`eval(...)`). Without
 * `'unsafe-eval'`, Chromium blocks those calls under a nonce-only script-src
 * and the App Router client never hydrates (AuthGate stays on "Checking
 * session"). Production builds do not need eval.
 */
export function documentScriptSrc(nonce: string): CspScriptSrc {
  if (process.env.NODE_ENV === "development") {
    return `'self' 'nonce-${nonce}' 'unsafe-eval'`;
  }
  return `'self' 'nonce-${nonce}'`;
}

/** Shared CSP directive list for middleware, next.config, and boundary tests. */
export function buildDocumentCsp(options: {
  apiOrigin?: string;
  scriptSrc: CspScriptSrc;
}): string {
  const apiOrigin = options.apiOrigin ?? API_ORIGIN;
  const connectSrc = [
    "'self'",
    apiOrigin,
    // Next.js dev HMR websocket (same host as the document).
    ...(process.env.NODE_ENV === "development" ? ["ws:", "wss:"] : []),
  ].join(" ");
  return [
    "default-src 'self'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "object-src 'none'",
    "frame-src 'none'",
    `script-src ${options.scriptSrc}`,
    // motion / next/font still emit inline styles without nonces.
    "style-src 'self' 'unsafe-inline'",
    `connect-src ${connectSrc}`,
  ].join("; ");
}
