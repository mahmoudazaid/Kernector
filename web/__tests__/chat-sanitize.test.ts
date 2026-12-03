import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  RUN_RENDERED_FIELDS,
  runDetailLines,
} from "@/lib/chat/run-details";
import { sanitizeStoredChatMessage } from "@/lib/chat/sanitize";

describe("sanitizeStoredChatMessage", () => {
  it("returns null only for a bad id/role/content/displayOnly", () => {
    expect(sanitizeStoredChatMessage(null)).toBeNull();
    expect(sanitizeStoredChatMessage("x")).toBeNull();
    expect(
      sanitizeStoredChatMessage({ role: "user", content: "hi" }),
    ).toBeNull();
    expect(
      sanitizeStoredChatMessage({ id: 1, role: "user", content: "hi" }),
    ).toBeNull();
    expect(
      sanitizeStoredChatMessage({
        id: "1",
        role: "system",
        content: "hi",
      }),
    ).toBeNull();
    expect(
      sanitizeStoredChatMessage({
        id: "1",
        role: "user",
        content: 3,
      }),
    ).toBeNull();
    expect(
      sanitizeStoredChatMessage({
        id: "1",
        role: "user",
        content: "hi",
        displayOnly: "yes",
      }),
    ).toBeNull();
  });

  it("keeps allowlisted chat workflow actions and drops malformed ones", () => {
    const kept = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "Ready",
      action: {
        kind: "start_workflow",
        workflow_id: "software-delivery.test-design",
        label: "Start Test Design",
        source_locator: {
          provider: "github",
          locator: "mahmoudazaid/Kernector#293",
        },
      },
    });
    expect(kept?.action).toEqual({
      kind: "start_workflow",
      workflow_id: "software-delivery.test-design",
      label: "Start Test Design",
      source_locator: {
        provider: "github",
        locator: "mahmoudazaid/Kernector#293",
      },
    });

    const dropped = sanitizeStoredChatMessage({
      id: "a-2",
      role: "assistant",
      content: "Ready",
      action: { kind: "invented", workflow_id: "x", label: "Nope" },
    });
    expect(dropped?.action).toBeUndefined();
  });

  it("keeps valid feedbackRating values and drops malformed ones", () => {
    expect(
      sanitizeStoredChatMessage({
        id: "a-1",
        role: "assistant",
        content: "answer",
        feedbackRating: "positive",
      })?.feedbackRating,
    ).toBe("positive");
    expect(
      sanitizeStoredChatMessage({
        id: "a-2",
        role: "assistant",
        content: "answer",
        feedbackRating: "negative",
      })?.feedbackRating,
    ).toBe("negative");
    expect(
      sanitizeStoredChatMessage({
        id: "a-3",
        role: "assistant",
        content: "answer",
        feedbackRating: null,
      })?.feedbackRating,
    ).toBeNull();
    // Persisted unrated messages include the key with undefined; omit the field.
    expect(
      sanitizeStoredChatMessage({
        id: "a-4",
        role: "assistant",
        content: "answer",
        feedbackRating: undefined,
      }),
    ).toEqual({
      id: "a-4",
      role: "assistant",
      content: "answer",
    });
    expect(
      sanitizeStoredChatMessage({
        id: "a-5",
        role: "assistant",
        content: "answer",
        feedbackRating: "up",
      })?.feedbackRating,
    ).toBeUndefined();
    expect(
      sanitizeStoredChatMessage({
        id: "a-6",
        role: "assistant",
        content: "answer",
        feedbackRating: 3,
      })?.feedbackRating,
    ).toBeUndefined();
  });

  it("keeps safe pendingApproval projections and drops malformed ones", () => {
    const kept = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "Waiting",
      pendingApproval: {
        approval_id: "c1",
        tool_name: "software_delivery.export_test_cases_google_drive",
        title: "Export test cases to Google Drive",
        summary: "Write selected titles as Markdown.",
        status: "pending",
        destination_label: "QA / Sprint 3",
        file_name: "issue-482.md",
        selected_title_count: 3,
      },
    });
    expect(kept?.pendingApproval).toEqual({
      approval_id: "c1",
      tool_name: "software_delivery.export_test_cases_google_drive",
      title: "Export test cases to Google Drive",
      summary: "Write selected titles as Markdown.",
      status: "pending",
      destination_label: "QA / Sprint 3",
      file_name: "issue-482.md",
      selected_title_count: 3,
    });

    const dropped = sanitizeStoredChatMessage({
      id: "a-2",
      role: "assistant",
      content: "Waiting",
      pendingApproval: { approval_id: "x" },
    });
    expect(dropped?.pendingApproval).toBeUndefined();
  });

  it("preserves unknown keys on toolRun", () => {
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "answer",
      toolRun: {
        summary: "s",
        calls: [],
        coverage: { covered: 3, total: 5 },
        confidence: 0.82,
        drive_file_name: "test-cases.md",
      },
    });

    expect(sanitized?.toolRun).toMatchObject({
      summary: "s",
      coverage: { covered: 3, total: 5 },
      confidence: 0.82,
      drive_file_name: "test-cases.md",
    });
  });

  it("preserves unknown keys on run (usage, warnings, …)", () => {
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "answer",
      run: {
        request_id: "r1",
        outcome: "success",
        tools: ["t1"],
        usage: { input: 10, output: 20 },
        warnings: ["slow retrieval"],
        retry_count: 2,
      },
    });

    expect(sanitized?.run).toEqual({
      request_id: "r1",
      outcome: "success",
      tools: ["t1"],
      usage: { input: 10, output: 20 },
      warnings: ["slow retrieval"],
      retry_count: 2,
    });
  });

  it("repairs a poisoned leaf without dropping siblings", () => {
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "answer",
      citations: [
        { source_id: "ok", source_type: "pdf", page_label: "3" },
        { source_id: "bad", quote: { nested: true } },
      ],
      toolRun: {
        summary: "s",
        calls: [
          { tool_name: "t", ok: true, summary: "fine" },
          { tool_name: "u", ok: true, summary: { bad: true } },
          null,
        ],
        drive_file_id: { bad: true },
        drive_file_name: "test-cases.md",
      },
    });

    expect(sanitized?.citations).toEqual([
      { source_id: "ok", source_type: "pdf", page_label: "3" },
    ]);
    expect(sanitized?.toolRun).toMatchObject({
      summary: "s",
      calls: [
        { tool_name: "t", ok: true, summary: "fine" },
        { tool_name: "u", ok: true },
      ],
      drive_file_name: "test-cases.md",
    });
    expect(sanitized?.toolRun).not.toHaveProperty("drive_file_id");
  });

  it("keeps citation workspace_id/name strings and drops bad types", () => {
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "answer",
      citations: [
        {
          source_id: "ok",
          source_type: "pdf",
          workspace_id: "ws-1",
          workspace_name: null,
        },
        {
          source_id: "named",
          source_type: "md",
          workspace_id: "ws-2",
          workspace_name: "Alpha",
        },
        { source_id: "bad", workspace_id: { nested: true } },
      ],
    });

    expect(sanitized?.citations).toEqual([
      {
        source_id: "ok",
        source_type: "pdf",
        workspace_id: "ws-1",
        workspace_name: null,
      },
      {
        source_id: "named",
        source_type: "md",
        workspace_id: "ws-2",
        workspace_name: "Alpha",
      },
    ]);
  });

  it("drops a malformed projection without taking the message", () => {
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "plain answer",
      citations: {},
      toolsUsed: "nope",
      run: "nope",
      toolRun: "nope",
    });

    expect(sanitized).toEqual({
      id: "a-1",
      role: "assistant",
      content: "plain answer",
    });
  });

  it("drops a non-string tools array on run while keeping other fields", () => {
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "answer",
      run: {
        request_id: "r1",
        tools: "not-an-array",
        usage: { input: 1 },
      },
    });

    expect(sanitized?.run).toEqual({
      request_id: "r1",
      usage: { input: 1 },
    });
  });

  it("repairs poisoned known run scalars while preserving unknown keys", () => {
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "answer",
      run: {
        latency_ms: { evil: 1 },
        model: { evil: 2 },
        outcome: ["x"],
        request_id: "r1",
        usage: { input: 1 },
      },
    });

    expect(sanitized?.run).toEqual({
      request_id: "r1",
      usage: { input: 1 },
    });
  });

  it("strips poisoned cost and provider without leaking into detail lines", () => {
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "answer",
      run: {
        request_id: "r1",
        cost: { evil: 1 },
        provider: { evil: 2 },
        total_tokens: 9,
      },
    });

    expect(sanitized?.run).toEqual({
      request_id: "r1",
      total_tokens: 9,
    });
    const lines = runDetailLines(sanitized?.run as never);
    expect(lines.join("|")).not.toContain("[object Object]");
    expect(lines).toContain("Tokens: 9");
    expect(lines).toContain("Cost: N/A");
  });

  it("never renders an object into a run detail line", () => {
    const run = Object.fromEntries(
      RUN_RENDERED_FIELDS.map((key) => [key, { evil: 1 }]),
    );
    const sanitized = sanitizeStoredChatMessage({
      id: "a-1",
      role: "assistant",
      content: "answer",
      run,
    });

    // Every rendered field was poisoned → all four type classes must be gone.
    expect(sanitized?.run).toEqual({});
    expect(runDetailLines(sanitized?.run as never).join("|")).not.toContain(
      "[object Object]",
    );
  });

  it("RUN_RENDERED_FIELDS covers every run key runDetailLines reads", () => {
    const src = readFileSync(
      join(__dirname, "..", "lib", "chat", "run-details.ts"),
      "utf8",
    );
    const body = src.slice(src.indexOf("export function runDetailLines"));
    // Detects direct `run.field` / `run["field"]` reads only. Line comments are
    // stripped so documenting an omitted field (e.g. `// not rendered: run.x`)
    // does not count as a read. Alias reads
    // (e.g. `const meta: Record<string, unknown> = run; meta.x`) are not caught —
    // if that form becomes common, collapse sanitize + projection onto one
    // shared field table instead of widening this scan again.
    const code = body
      .split("\n")
      .filter((line) => !line.trim().startsWith("//"))
      .join("\n");
    const read = new Set(
      [
        ...code.matchAll(
          /\brun(?:\.([a-z_0-9]+)|\[["']([a-z_0-9]+)["']\])/g,
        ),
      ].map((m) => m[1] ?? m[2]),
    );
    expect([...read].sort()).toEqual([...RUN_RENDERED_FIELDS].sort());
  });
});
