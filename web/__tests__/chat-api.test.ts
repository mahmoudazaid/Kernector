import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api/client";
import { askChat, CHAT_ASK_TIMEOUT_MS } from "@/lib/api/chat";

describe("askChat", () => {
  it("POSTs the ask body with a long default timeout", async () => {
    const request = vi.fn().mockResolvedValue({
      answer: "ok",
      citations: [],
      tools_used: [],
      run: null,
      tool_run: null,
    });

    await askChat({
      baseUrl: "http://127.0.0.1:8000",
      body: {
        query: "What is the policy?",
        history: [{ role: "user", content: "earlier" }],
        runtime: {
          provider: "openrouter",
          model: "m",
          settings: { temperature: 0.3 },
        },
      },
      request,
    });

    expect(request).toHaveBeenCalledWith({
      baseUrl: "http://127.0.0.1:8000",
      path: "/api/v1/chat/ask",
      method: "POST",
      body: {
        query: "What is the policy?",
        history: [{ role: "user", content: "earlier" }],
        runtime: {
          provider: "openrouter",
          model: "m",
          settings: { temperature: 0.3 },
        },
      },
      signal: undefined,
      timeoutMs: CHAT_ASK_TIMEOUT_MS,
    });
    expect(CHAT_ASK_TIMEOUT_MS).toBe(120_000);
  });

  it("propagates ApiError from the request", async () => {
    const request = vi.fn().mockRejectedValue(
      new ApiError({
        status: 502,
        title: "Provider error",
        detail: "The model provider could not complete the request.",
        code: "provider_error",
      }),
    );

    await expect(
      askChat({
        baseUrl: "http://127.0.0.1:8000",
        body: { query: "hello" },
        request,
      }),
    ).rejects.toMatchObject({ status: 502, code: "provider_error" });
  });

  it("DELETEs a conversation checkpoint", async () => {
    const request = vi.fn().mockResolvedValue(undefined);
    const { clearChatCheckpoint } = await import("@/lib/api/chat");

    await clearChatCheckpoint({
      baseUrl: "http://127.0.0.1:8000",
      conversationId: "conv-1",
      request,
    });

    expect(request).toHaveBeenCalledWith({
      baseUrl: "http://127.0.0.1:8000",
      path: "/api/v1/chat/threads/conv-1/checkpoint",
      method: "DELETE",
      signal: undefined,
      timeoutMs: undefined,
    });
  });

  it("retries clearChatCheckpointBestEffort once on failure", async () => {
    const request = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError({
          status: 503,
          title: "busy",
          detail: "try again",
          code: "unavailable",
        }),
      )
      .mockResolvedValueOnce(undefined);
    const { clearChatCheckpointBestEffort } = await import("@/lib/api/chat");

    await expect(
      clearChatCheckpointBestEffort({
        baseUrl: "http://127.0.0.1:8000",
        conversationId: "conv-2",
        request,
      }),
    ).resolves.toBe(true);
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("POSTs a tool-approval decision", async () => {
    const request = vi.fn().mockResolvedValue({
      answer: "Exported.",
      citations: [],
      tools_used: [],
      cancelled: false,
      pending_approval: null,
    });
    const { decideToolApproval } = await import("@/lib/api/chat");

    await decideToolApproval({
      baseUrl: "http://127.0.0.1:8000",
      conversationId: "conv/1",
      approvalId: "a/1",
      body: { decision: "approve" },
      request,
    });

    expect(request).toHaveBeenCalledWith({
      baseUrl: "http://127.0.0.1:8000",
      path: "/api/v1/chat/threads/conv%2F1/approvals/a%2F1",
      method: "POST",
      body: { decision: "approve" },
      signal: undefined,
      timeoutMs: CHAT_ASK_TIMEOUT_MS,
    });
  });
});
