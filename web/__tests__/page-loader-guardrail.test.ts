import { readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";
import { SCAN_DIRS, WEB_ROOT, walk } from "./support/scan";

const LOADING_STATE = "components/states/LoadingState.tsx";
const ROOT_LOADING = join(WEB_ROOT, "app", "loading.tsx");

/**
 * ADR 0003 §10 — every `<LoadingState` must sit inside `.kern-content-state`
 * (typically under `aria-busy="true"`) so the brand mark centers in `.kern-main`.
 * Pinning a loader under a page heading in a narrow column is the regression
 * that already hit Settings and Users.
 */
describe("page loader centering guardrail", () => {
  it("keeps LoadingState inside kern-content-state (no heading + loader column)", () => {
    const hits: string[] = [];
    for (const root of SCAN_DIRS) {
      for (const file of walk(root)) {
        const rel = relative(WEB_ROOT, file);
        if (rel === LOADING_STATE) {
          continue;
        }
        const source = readFileSync(file, "utf8");
        if (!source.includes("<LoadingState")) {
          continue;
        }
        const lines = source.split("\n");
        for (let i = 0; i < lines.length; i++) {
          if (!/<LoadingState\b/.test(lines[i])) {
            continue;
          }
          const windowStart = Math.max(0, i - 12);
          const context = lines.slice(windowStart, i + 1).join("\n");
          if (!/kern-content-state/.test(context)) {
            hits.push(
              `${rel}:${i + 1} <LoadingState without kern-content-state in prior lines`,
            );
          }
          if (/kern-page-heading/.test(context) && !/aria-busy/.test(context)) {
            hits.push(
              `${rel}:${i + 1} page heading + LoadingState without aria-busy wrapper`,
            );
          }
        }
      }
    }
    expect(hits).toEqual([]);
  });

  it("does not mount a second full-pane loader from app/loading.tsx", () => {
    const source = readFileSync(ROOT_LOADING, "utf8");
    expect(source).toMatch(/return null/);
    expect(source).not.toMatch(/from ["']@\/components\/.*Loader/);
    expect(source).not.toMatch(/<(LoadingState|Loader)\b/);
  });
});
