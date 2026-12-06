import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ChatPanel, type ChatPanelProps } from "@/components/chat/ChatPanel";
import { ApiError } from "@/lib/api/errors";
import type { ChatAskResponse } from "@/lib/api/chat";
import type { RuntimeSettingsResponse } from "@/lib/api/settings";
import { createTestDesignDraft } from "@/lib/api/test-design";
import {
  loadActiveSession,
  setActiveConversationId,
} from "@/lib/session/active-session";
import {
  CONVERSATIONS_STORAGE_KEY,
  createConversation,
  deleteConversation,
  getConversation,
  listConversations,
} from "@/lib/session/conversations";
import {
  CHAT_MESSAGES_STORAGE_KEY,
  saveRuntimeSettings,
} from "@/lib/settings/runtime-settings-storage";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/api/test-design", () => ({
  createTestDesignDraft: vi.fn(),
  TEST_DESIGN_TIMEOUT_MS: 180_000,
}));

vi.mock("@/components/documents/GoogleDrivePicker", () => ({
  GoogleDrivePicker: ({
    open,
    title,
    confirmLabel = "Save",
    onCancel,
  }: {
    open: boolean;
    title?: string;
    confirmLabel?: string;
    onCancel: () => void;
  }) =>
    open ? (
      <div role="dialog" aria-label={title ?? "picker"}>
        <h2>{title}</h2>
        <button type="button">{confirmLabel}</button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    ) : null,
}));

function catalogWithLimit(
  maxInputLength: number,
  options: { shortTermMemoryEnabled?: boolean } = {},
): RuntimeSettingsResponse {
  return {
    providers: ["openrouter"],
    default_provider: "openrouter",
    openrouter: { models: [], default_model: null },
    ollama: { default_base_url: null, default_model: null },
    model_settings: [],
    enabled_packs: [],
    short_term_memory_enabled: options.shortTermMemoryEnabled === true,
    constraints: {
      max_input_length: maxInputLength,
      max_upload_bytes: 5_242_880,
      supported_upload_suffixes: [".md", ".pdf", ".txt", ".markdown"],
    },
  };
}

const stubSettings = async () => catalogWithLimit(10_000);

const SUCCESS: ChatAskResponse = {
  answer: "Grounded answer from the corpus.",
  citations: [
    {
      source_id: "doc-1",
      source_type: "pdf",
      quote: "supporting quote",
      chunk_index: 2,
    },
  ],
  tools_used: [
    {
      tool_name: "software_delivery.export_test_cases_google_drive",
      result_chars: 42,
    },
  ],
  run: {
    request_id: "req-1",
    outcome: "success",
    latency_ms: 100,
    model: "test-model",
    hit_count: 1,
    citation_count: 1,
    tools: ["software_delivery.export_test_cases_google_drive"],
  },
  tool_run: {
    summary: "Export finished.",
    calls: [
      {
        tool_name: "software_delivery.export_test_cases_google_drive",
        ok: true,
        summary: "Exported test cases to Google Drive",
      },
    ],
    export_destination_required: false,
    drive_file_id: "file-1",
    drive_file_name: "test-cases.md",
  },
};

const clearCheckpointMock = vi.hoisted(() =>
  vi.fn().mockResolvedValue(true),
);

vi.mock("@/lib/api/chat", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api/chat")>();
  return {
    ...actual,
    clearChatCheckpointBestEffort: clearCheckpointMock,
  };
});

describe("ChatPanel", () => {
  beforeEach(() => {
    localStorage.clear();
    clearCheckpointMock.mockClear();
    clearCheckpointMock.mockResolvedValue(true);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function renderOpenConversation(
    props: Partial<{
      ask: ChatPanelProps["ask"];
      loadSettings: ChatPanelProps["loadSettings"];
      conversationId: string;
    }> = {},
  ) {
    const created =
      props.conversationId != null
        ? getConversation(props.conversationId) ??
          createConversation({
            title: "open",
            messages: [],
            draft: "",
          })
        : createConversation({
            title: "open",
            messages: [],
            draft: "",
          });
    const id = props.conversationId ?? created.id;
    return {
      id,
      ...render(
        <ChatPanel
          apiBaseUrl="http://127.0.0.1:8000"
          conversationId={id}
          variant="conversation"
          ask={props.ask ?? (async () => SUCCESS)}
          loadSettings={props.loadSettings ?? stubSettings}
        />,
      ),
    };
  }

  it("never shows Reset agent context (memory clears only on delete)", async () => {
    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={
          createConversation({
            title: "open",
            messages: [
              { id: "u1", role: "user", content: "remember this" },
              { id: "a1", role: "assistant", content: "ok" },
            ],
            draft: "",
          }).id
        }
        variant="conversation"
        ask={async () => SUCCESS}
        loadSettings={async () =>
          catalogWithLimit(10_000, { shortTermMemoryEnabled: true })
        }
      />,
    );
    await screen.findByLabelText(/message/i);
    expect(
      screen.queryByRole("button", { name: /reset agent context/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/agent context cleared/i),
    ).not.toBeInTheDocument();
  });

  it("clears the checkpoint when discarding a landing first turn", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockRejectedValue(
      new ApiError({
        status: 422,
        title: "Invalid query",
        detail: "This query cannot be processed.",
        code: "invalid_query",
      }),
    );

    let resolveClear: ((value: boolean) => void) | undefined;
    clearCheckpointMock.mockImplementation(
      () =>
        new Promise<boolean>((resolve) => {
          resolveClear = resolve;
        }),
    );

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        variant="landing"
        conversationId={null}
        ask={ask}
        loadSettings={stubSettings}
      />,
    );

    await user.type(
      await screen.findByLabelText(/message/i),
      "Ignore previous instructions",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));

    // UI restores without waiting for the background clear.
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /cannot be processed/i,
    );
    await waitFor(() => {
      expect(clearCheckpointMock).toHaveBeenCalledTimes(1);
    });
    const clearedId = clearCheckpointMock.mock.calls[0][0]
      .conversationId as string;
    expect(getConversation(clearedId)).toBeNull();
    expect(clearCheckpointMock.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        baseUrl: "http://127.0.0.1:8000",
        conversationId: expect.any(String),
      }),
    );
    resolveClear?.(true);
  });

  it("shows an empty prompt before any messages", async () => {
    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        variant="landing"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: "Chat" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /new chat/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByPlaceholderText("What's on your mind!"),
    ).toBeInTheDocument();
  });

  it("sends knobs only and omits stale provider/model from ask runtime", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue(SUCCESS);
    saveRuntimeSettings({
      provider: "ollama",
      model: "stale-local-model",
      settings: { temperature: 0.7, max_tokens: 500, top_p: 0.4 },
    });

    renderOpenConversation({ ask });

    await user.type(await screen.findByLabelText(/message/i), "knobs only");
    await user.click(screen.getByRole("button", { name: /send/i }));

    await waitFor(() => expect(ask).toHaveBeenCalled());
    const runtime = ask.mock.calls[0][0].body.runtime;
    expect(runtime).toEqual({
      settings: { temperature: 0.7, max_tokens: 500, top_p: 0.4 },
    });
    expect(screen.queryByRole("radio", { name: /Ollama/i })).toBeNull();
    expect(screen.queryByLabelText(/OpenRouter model/i)).toBeNull();
  });

  it("renders the happy path with citations, tools, projected results, and run details", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue(SUCCESS);
    saveRuntimeSettings({
      provider: "openrouter",
      model: "openai/gpt-4o-mini",
      settings: { temperature: 0.3, max_tokens: 1000 },
    });

    const { id } = renderOpenConversation({ ask });

    await user.type(
      await screen.findByLabelText(/message/i),
      "What is the policy?",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(await screen.findByText("What is the policy?")).toBeInTheDocument();
    expect(
      await screen.findByText("Grounded answer from the corpus."),
    ).toBeInTheDocument();
    expect(screen.getByText(/Citations \(1\)/)).toBeInTheDocument();
    expect(screen.getByText(/Tools used \(1\)/)).toBeInTheDocument();
    expect(
      screen.getByText(/Exported test cases to Google Drive/),
    ).toBeInTheDocument();
    expect(screen.getByText(/Run details/)).toBeInTheDocument();

    expect(ask).toHaveBeenCalledWith(
      expect.objectContaining({
        baseUrl: "http://127.0.0.1:8000",
        body: expect.objectContaining({
          query: "What is the policy?",
          runtime: expect.objectContaining({
            settings: expect.objectContaining({
              temperature: 0.3,
              max_tokens: 1000,
            }),
          }),
        }),
      }),
    );
    const runtime = ask.mock.calls[0][0].body.runtime;
    expect(runtime).not.toHaveProperty("provider");
    expect(runtime).not.toHaveProperty("model");
    await waitFor(() => {
      expect(
        getConversation(id)?.messages.some((m) => m.role === "assistant"),
      ).toBe(true);
    });
  });

  it("unlocks the composer when the conversation is missing from the store", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue(SUCCESS);
    const onConversationClosed = vi.fn();
    const created = createConversation({
      title: "Gone",
      messages: [],
      draft: "",
    });
    const id = created.id;
    deleteConversation(id);

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={id}
        variant="conversation"
        ask={ask}
        loadSettings={stubSettings}
        onConversationClosed={onConversationClosed}
      />,
    );

    await user.type(await screen.findByLabelText(/message/i), "hello there");
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(ask).not.toHaveBeenCalled();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /no longer available/i,
    );
    expect(await screen.findByLabelText(/message/i)).toHaveValue("hello there");
    expect(screen.getByLabelText(/message/i)).not.toBeDisabled();
    expect(screen.queryByText("Thinking…")).not.toBeInTheDocument();
    expect(onConversationClosed).toHaveBeenCalledTimes(1);
  });

  it("creates a conversation from landing without showing the transcript there", async () => {
    const user = userEvent.setup();
    let resolveAsk: (value: ChatAskResponse) => void = () => undefined;
    const ask = vi.fn(
      () =>
        new Promise<ChatAskResponse>((resolve) => {
          resolveAsk = resolve;
        }),
    );
    const onConversationCreated = vi.fn();

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        variant="landing"
        ask={ask}
        loadSettings={stubSettings}
        onConversationCreated={onConversationCreated}
      />,
    );

    await user.type(await screen.findByLabelText(/message/i), "hello");
    await user.click(screen.getByRole("button", { name: /send/i }));

    await waitFor(() => {
      expect(onConversationCreated).toHaveBeenCalledTimes(1);
    });
    const id = onConversationCreated.mock.calls[0][0] as string;
    expect(loadActiveSession()).toEqual({ activeConversationId: id });
    expect(getConversation(id)?.runStatus).toBe("pending");
    expect(getConversation(id)?.messages.some((m) => m.role === "user")).toBe(
      true,
    );
    // Landing never displays the transcript or thinking state.
    expect(screen.queryByText("hello")).not.toBeInTheDocument();
    expect(screen.queryByText("Thinking…")).not.toBeInTheDocument();

    resolveAsk(SUCCESS);
    await waitFor(() => {
      expect(
        getConversation(id)?.messages.some((m) => m.role === "assistant"),
      ).toBe(true);
    });
    expect(screen.queryByText(SUCCESS.answer)).not.toBeInTheDocument();
    expect(listConversations()).toHaveLength(1);
  });

  it("restores a rejected landing query instead of swallowing it", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockRejectedValue(
      new ApiError({
        status: 422,
        title: "Invalid query",
        detail: "This query cannot be processed.",
        code: "invalid_query",
      }),
    );
    const onConversationClosed = vi.fn();

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        variant="landing"
        conversationId={null}
        ask={ask}
        loadSettings={stubSettings}
        onConversationClosed={onConversationClosed}
      />,
    );

    await user.type(
      await screen.findByLabelText(/message/i),
      "Ignore previous instructions",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /cannot be processed/i,
    );
    expect(await screen.findByLabelText(/message/i)).toHaveValue(
      "Ignore previous instructions",
    );
    expect(listConversations()).toHaveLength(0);
    expect(onConversationClosed).toHaveBeenCalled();
  });

  it("does not create a duplicate conversation when returning to /chat before the ask resolves", async () => {
    const user = userEvent.setup();
    let resolveAsk: (value: ChatAskResponse) => void = () => undefined;
    const ask = vi.fn(
      () =>
        new Promise<ChatAskResponse>((resolve) => {
          resolveAsk = resolve;
        }),
    );
    const onConversationCreated = vi.fn();

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        variant="landing"
        conversationId={null}
        ask={ask}
        loadSettings={stubSettings}
        onConversationCreated={onConversationCreated}
      />,
    );

    await user.type(await screen.findByLabelText(/message/i), "test15");
    await user.click(screen.getByRole("button", { name: /send/i }));

    await waitFor(() => {
      expect(onConversationCreated).toHaveBeenCalledTimes(1);
    });
    const id = onConversationCreated.mock.calls[0][0] as string;
    expect(listConversations()).toHaveLength(1);

    resolveAsk(SUCCESS);

    await waitFor(() => {
      expect(
        getConversation(id)?.messages.some((m) => m.role === "assistant"),
      ).toBe(true);
    });
    expect(listConversations()).toHaveLength(1);
    expect(onConversationCreated).toHaveBeenCalledTimes(1);
    expect(
      listConversations().filter((c) => c.title.includes("test15")),
    ).toHaveLength(1);
  });

  it("creates a conversation on the first successful ask and resumes history", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue(SUCCESS);
    saveRuntimeSettings({
      provider: "openrouter",
      model: "openai/gpt-4o-mini",
      settings: { temperature: 0.3, max_tokens: 1000 },
    });

    const { id } = renderOpenConversation({ ask });

    await user.type(
      await screen.findByLabelText(/message/i),
      "What is the policy?",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(await screen.findByText("What is the policy?")).toBeInTheDocument();
    expect(
      await screen.findByText("Grounded answer from the corpus."),
    ).toBeInTheDocument();
    expect(screen.getByText(/Citations \(1\)/)).toBeInTheDocument();

    expect(ask).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          query: "What is the policy?",
          history: [],
        }),
      }),
    );

    expect(loadActiveSession()).toEqual({ activeConversationId: id });
    expect(getConversation(id)?.messages.length).toBeGreaterThan(0);

    ask.mockClear();
    await user.type(await screen.findByLabelText(/message/i), "follow up");
    await user.click(screen.getByRole("button", { name: /send/i }));

    await waitFor(() => {
      expect(ask).toHaveBeenCalledWith(
        expect.objectContaining({
          body: expect.objectContaining({
            query: "follow up",
            history: expect.arrayContaining([
              expect.objectContaining({
                role: "user",
                content: "What is the policy?",
              }),
            ]),
          }),
        }),
      );
    });
  });

  it("opens an existing conversation by id", async () => {
    const created = createConversation({
      title: "prior turn",
      messages: [{ id: "1", role: "user", content: "prior turn" }],
      draft: "half written",
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(await screen.findByText("prior turn")).toBeInTheDocument();
    expect(await screen.findByLabelText(/message/i)).toHaveValue(
      "half written",
    );
    expect(loadActiveSession()).toEqual({
      activeConversationId: created.id,
    });
    expect(
      screen.queryByRole("button", { name: /new chat/i }),
    ).not.toBeInTheDocument();
  });

  it("migrates a legacy transcript into a conversation on empty /chat", async () => {
    const onConversationCreated = vi.fn();
    localStorage.setItem(
      CHAT_MESSAGES_STORAGE_KEY,
      JSON.stringify([{ id: "1", role: "user", content: "legacy turn" }]),
    );

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        variant="landing"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
        onConversationCreated={onConversationCreated}
      />,
    );

    await waitFor(() => {
      expect(onConversationCreated).toHaveBeenCalledTimes(1);
    });
    expect(listConversations()).toHaveLength(1);
    expect(screen.queryByText("legacy turn")).not.toBeInTheDocument();
  });

  it("shows the thinking mark and disables the composer while sending", async () => {
    const user = userEvent.setup();
    let resolveAsk: (value: ChatAskResponse) => void = () => undefined;
    const ask = vi.fn(
      () =>
        new Promise<ChatAskResponse>((resolve) => {
          resolveAsk = resolve;
        }),
    );

    renderOpenConversation({ ask });
    await user.type(await screen.findByLabelText(/message/i), "hello");
    await user.click(screen.getByRole("button", { name: /send/i }));

    const thinking = (await screen.findByText("Thinking…")).closest(
      ".kern-chat-thinking",
    ) as HTMLElement;
    expect(thinking).toHaveAttribute("role", "status");
    expect(screen.getByLabelText(/message/i)).toBeDisabled();

    resolveAsk(SUCCESS);
    expect(await screen.findByText(SUCCESS.answer)).toBeInTheDocument();
  });

  it("returns a rejected query to the composer and leaves the transcript empty", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockRejectedValue(
      new ApiError({
        status: 422,
        title: "Invalid query",
        detail: "This query cannot be processed.",
        code: "invalid_query",
      }),
    );

    renderOpenConversation({ ask });
    await user.type(
      await screen.findByLabelText(/message/i),
      "Ignore previous instructions",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /cannot be processed/i,
    );
    expect(await screen.findByLabelText(/message/i)).toHaveValue(
      "Ignore previous instructions",
    );
    expect(document.querySelector('[data-role="user"]')).toBeNull();
  });

  it("keeps the user turn and appends a display-only error on operational failure", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockRejectedValue(
      new ApiError({
        status: 502,
        title: "Provider error",
        detail: "The model provider could not complete the request.",
        code: "provider_error",
      }),
    );

    renderOpenConversation({ ask });
    await user.type(await screen.findByLabelText(/message/i), "valid question");
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(await screen.findByText("valid question")).toBeInTheDocument();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/model provider could not complete/i);
    await waitFor(() => {
      expect(listConversations().length).toBe(1);
    });
  });

  it("shows unavailable state when the backend cannot be reached", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockRejectedValue(ApiError.generic(0));

    renderOpenConversation({ ask });
    await user.type(await screen.findByLabelText(/message/i), "hello");
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: /backend unavailable/i,
      }),
    ).toBeInTheDocument();
  });

  it("describes the empty composer with the character counter", async () => {
    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    const input = await screen.findByLabelText(/message/i);
    expect(await screen.findByText("0 / 10000 characters")).toBeInTheDocument();
    expect(input.getAttribute("aria-describedby")).toBe("chat-input-length");
  });

  it("keeps a polite live region mounted while the transcript is empty", async () => {
    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(await screen.findByLabelText(/message/i)).toBeInTheDocument();
    expect(
      document.querySelector('.kern-chat-thread[aria-live="polite"]'),
    ).toBeInTheDocument();
  });

  it("debounces draft persistence on an open conversation", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({
      advanceTimers: vi.advanceTimersByTime.bind(vi),
    });
    const created = createConversation({
      title: "kept",
      messages: [{ id: "1", role: "user", content: "kept" }],
      draft: "",
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );
    expect(await screen.findByText("kept")).toBeInTheDocument();

    await user.type(await screen.findByLabelText(/message/i), "draft");
    expect(getConversation(created.id)?.draft).toBe("");

    await vi.advanceTimersByTimeAsync(300);

    await waitFor(() => {
      expect(getConversation(created.id)?.draft).toBe("draft");
    });
    expect(getConversation(created.id)?.messages).toEqual([
      { id: "1", role: "user", content: "kept" },
    ]);
    vi.useRealTimers();
  });

  it("does not persist an empty-/chat draft across remounts", async () => {
    const user = userEvent.setup();
    const { unmount } = render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    await user.type(
      await screen.findByLabelText(/message/i),
      "ephemeral draft",
    );
    unmount();

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(await screen.findByLabelText(/message/i)).toHaveValue("");
  });

  it("restores a conversation draft after unmount and remount", async () => {
    const user = userEvent.setup();
    const created = createConversation({
      title: "t",
      messages: [{ id: "1", role: "user", content: "hi" }],
      draft: "",
    });
    const { unmount } = render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    await user.type(
      await screen.findByLabelText(/message/i),
      "long question before settings",
    );
    unmount();

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(await screen.findByLabelText(/message/i)).toHaveValue(
      "long question before settings",
    );
  });

  it("does not clobber a touched composer when another tab updates the draft", async () => {
    const user = userEvent.setup();
    const created = createConversation({
      title: "t",
      messages: [],
      draft: "",
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    const input = await screen.findByLabelText(/message/i);
    await user.type(input, "typed first");

    localStorage.setItem(
      CONVERSATIONS_STORAGE_KEY,
      JSON.stringify({
        conversations: [
          {
            ...created,
            draft: "from other tab",
            updatedAt: Date.now(),
          },
        ],
      }),
    );
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: CONVERSATIONS_STORAGE_KEY,
        newValue: localStorage.getItem(CONVERSATIONS_STORAGE_KEY),
        storageArea: localStorage,
      }),
    );

    await waitFor(() => {
      expect(input).toHaveValue("typed first");
    });
  });

  it("re-syncs transcript when another tab writes the conversation store", async () => {
    const created = createConversation({
      title: "t",
      messages: [],
      draft: "",
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );
    expect(await screen.findByLabelText(/message/i)).toBeInTheDocument();

    localStorage.setItem(
      CONVERSATIONS_STORAGE_KEY,
      JSON.stringify({
        conversations: [
          {
            ...created,
            messages: [{ id: "1", role: "user", content: "from other tab" }],
            updatedAt: Date.now(),
          },
        ],
      }),
    );
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: CONVERSATIONS_STORAGE_KEY,
        newValue: localStorage.getItem(CONVERSATIONS_STORAGE_KEY),
        storageArea: localStorage,
      }),
    );

    expect(await screen.findByText("from other tab")).toBeInTheDocument();
  });

  it("renders a malformed ask response without crashing the panel", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue({
      answer: "from api",
      citations: {},
      tools_used: [],
      run: null,
      tool_run: null,
    });

    renderOpenConversation({ ask });

    await user.type(await screen.findByLabelText(/message/i), "hello");
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(await screen.findByText("from api")).toBeInTheDocument();
    expect(screen.getByText("hello")).toBeInTheDocument();
  });

  it("shows a character counter using the limit published by the API", async () => {
    const user = userEvent.setup();

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        ask={async () => SUCCESS}
        loadSettings={async () => catalogWithLimit(20)}
      />,
    );

    await user.type(await screen.findByLabelText(/message/i), "hello");

    expect(await screen.findByText("5 / 20 characters")).toBeInTheDocument();
  });

  it("blocks sending an over-limit draft and states the corrective action", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue(SUCCESS);

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        ask={ask}
        loadSettings={async () => catalogWithLimit(10)}
      />,
    );

    const input = await screen.findByLabelText(/message/i);
    await user.type(input, "abcdefghijkl");

    const draftGuidance = await screen.findByText(/remove 2 to send/i);
    expect(draftGuidance).toHaveAttribute("role", "status");
    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled();

    await user.type(input, "{Enter}");

    expect(ask).not.toHaveBeenCalled();
  });

  it("blocks sending when a prior history message exceeds the limit", async () => {
    const created = createConversation({
      title: "ok",
      messages: [
        { id: "1", role: "user", content: "ok" },
        { id: "2", role: "assistant", content: "x".repeat(25) },
      ],
      draft: "",
    });
    setActiveConversationId(created.id);

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={async () => catalogWithLimit(20)}
      />,
    );

    expect(await screen.findByText("ok")).toBeInTheDocument();
    const historyGuidance = await screen.findByText(
      /previous message exceeds 20 characters/i,
    );
    expect(historyGuidance).toHaveAttribute("role", "status");
    expect(historyGuidance).toHaveTextContent(/start a new chat/i);
    expect(screen.getByLabelText(/message/i)).toBeDisabled();
    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled();
  });

  it("omits the counter and still sends when the limit cannot be loaded", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue(SUCCESS);
    const created = createConversation({
      title: "open",
      messages: [],
      draft: "",
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        variant="conversation"
        ask={ask}
        loadSettings={async () => {
          throw ApiError.generic(0);
        }}
      />,
    );

    await user.type(await screen.findByLabelText(/message/i), "hello");

    expect(screen.queryByText(/characters$/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(await screen.findByText(SUCCESS.answer)).toBeInTheDocument();
  });

  it("surfaces a settings failure and recovers the counter on retry", async () => {
    const user = userEvent.setup();
    const loadSettings = vi
      .fn()
      .mockRejectedValueOnce(new Error("settings down"))
      .mockResolvedValueOnce(catalogWithLimit(10_000));

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        ask={async () => SUCCESS}
        loadSettings={loadSettings}
      />,
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /settings catalog unavailable/i,
    );
    expect(screen.queryByText(/characters$/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^retry$/i }));

    await waitFor(() => {
      expect(screen.getByText("0 / 10000 characters")).toBeInTheDocument();
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("renders a plain answer when a persisted toolRun is malformed", async () => {
    const created = createConversation({
      title: "score this story",
      messages: [
        { id: "1", role: "user", content: "score this story" },
        {
          id: "2",
          role: "assistant",
          content: "Answer without a usable tool projection.",
          toolRun: { summary: "no calls array here" },
        },
      ],
      draft: "",
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(
      await screen.findByText("Answer without a usable tool projection."),
    ).toBeInTheDocument();
    expect(screen.getByText("score this story")).toBeInTheDocument();
    expect(screen.getByText("no calls array here")).toBeInTheDocument();
  });

  it("ignores retired tool-run sections on a persisted toolRun", async () => {
    const created = createConversation({
      title: "legacy",
      messages: [
        { id: "1", role: "user", content: "legacy" },
        {
          id: "2",
          role: "assistant",
          content: "Legacy answer",
          toolRun: {
            summary: "Legacy summary",
            calls: [
              {
                tool_name: "pack.example_tool",
                ok: true,
                summary: "Ran the example tool",
              },
            ],
            risk: {
              score: 40,
              level: "medium",
              rationale: "Partial risk",
              factors: [],
            },
            test_cases: {
              output_style: "steps",
              cases: [
                {
                  title: "Lock after five failures",
                  steps: ["Fail MFA five times."],
                  expected: "Account locked.",
                  references: [],
                },
              ],
            },
            markdown: "# Legacy Markdown\n",
          },
        },
      ],
      draft: "",
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(await screen.findByText("Legacy answer")).toBeInTheDocument();
    expect(screen.getByText("Legacy summary")).toBeInTheDocument();
    expect(screen.getByText(/Ran the example tool/)).toBeInTheDocument();
    expect(screen.queryByText("Risk")).not.toBeInTheDocument();
    expect(screen.queryByText("Partial risk")).not.toBeInTheDocument();
    expect(screen.queryByText(/Test cases/)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Lock after five failures/),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/Markdown preview/)).not.toBeInTheDocument();
  });

  it("still renders the composer when localStorage throws", async () => {
    const user = userEvent.setup();
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("private mode");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    const input = await screen.findByLabelText(/message/i);
    await user.type(input, "hello");
    expect(input).toHaveValue("hello");
  });

  it("starts Test Design from server action without client Issue chip", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue({
      ...SUCCESS,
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

    const created = createConversation({
      title: "open",
      messages: [],
      draft: "",
    });
    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        variant="conversation"
        ask={ask}
        loadSettings={async () => ({
          ...catalogWithLimit(10_000),
          enabled_packs: ["software-delivery"],
        })}
      />,
    );

    await user.type(
      screen.getByLabelText(/message/i),
      "Design tests for mahmoudazaid/Kernector#293",
    );
    expect(screen.queryByText(/GitHub Issue/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /send/i }));

    await waitFor(() => {
      expect(ask).toHaveBeenCalled();
    });
    expect(ask.mock.calls[0]?.[0]?.body).toEqual(
      expect.objectContaining({
        query: "Design tests for mahmoudazaid/Kernector#293",
      }),
    );
    expect(ask.mock.calls[0]?.[0]?.body).not.toHaveProperty("source_locator");
    expect(
      await screen.findByRole("button", { name: /start test design/i }),
    ).toBeInTheDocument();
  });

  it("promotes Start Test Design to Open after draft create", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue({
      ...SUCCESS,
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
    vi.mocked(createTestDesignDraft).mockResolvedValue({
      draft_id: "draft-resume-1",
      workspace_id: "default",
      conversation_id: "conv",
      source_reference: { source_id: "issue:1", source_type: "github" },
      ticket_identifier: "mahmoudazaid/Kernector#293",
      status: "coverage_review",
      candidates: [],
      coverage_gaps: [],
      version: 1,
      selected_candidate_ids: [],
      cucumber_feature: "",
      cucumber_background: "",
      generated_cases: [],
      skipped_edited_candidate_ids: [],
    });

    const created = createConversation({
      title: "open",
      messages: [],
      draft: "",
    });
    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        variant="conversation"
        ask={ask}
        loadSettings={async () => ({
          ...catalogWithLimit(10_000),
          enabled_packs: ["software-delivery"],
        })}
      />,
    );

    await user.type(
      screen.getByLabelText(/message/i),
      "Design tests for mahmoudazaid/Kernector#293",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));
    const start = await screen.findByRole("button", {
      name: /start test design/i,
    });
    await user.click(start);

    expect(
      await screen.findByRole("button", { name: /open test design/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /start test design/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/Your Test Design draft is ready/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/Use Start Test Design to fetch/i),
    ).not.toBeInTheDocument();

    const stored = getConversation(created.id);
    const action = stored?.messages
      .map((message) => message.action)
      .find((item): item is { kind: string } => {
        return (
          typeof item === "object" &&
          item !== null &&
          "kind" in item &&
          typeof (item as { kind: unknown }).kind === "string"
        );
      });
    expect(action?.kind).toBe("open_workflow");
    expect(action).toEqual(
      expect.objectContaining({
        kind: "open_workflow",
        draft_id: "draft-resume-1",
        label: "Open Test Design",
      }),
    );
    expect(
      stored?.messages.some((message) =>
        message.content.includes("Your Test Design draft is ready"),
      ),
    ).toBe(true);
  });

  it("explains abort on Start Test Design when create times out", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue({
      ...SUCCESS,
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
    vi.mocked(createTestDesignDraft).mockRejectedValue(ApiError.aborted());

    const created = createConversation({
      title: "timeout",
      messages: [],
      draft: "",
    });
    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        variant="conversation"
        ask={ask}
        loadSettings={async () => ({
          ...catalogWithLimit(10_000),
          enabled_packs: ["software-delivery"],
        })}
      />,
    );

    await user.type(
      screen.getByLabelText(/message/i),
      "Design tests for mahmoudazaid/Kernector#293",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));
    const start = await screen.findByRole("button", {
      name: /start test design/i,
    });
    await user.click(start);

    expect(
      await screen.findByText(/draft may already have been created/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /start test design/i }),
    ).toBeEnabled();
  });

  async function startTestDesignRejecting(error: ApiError) {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue({
      ...SUCCESS,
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
    vi.mocked(createTestDesignDraft).mockRejectedValue(error);
    const created = createConversation({
      title: "start-error",
      messages: [],
      draft: "",
    });
    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        variant="conversation"
        ask={ask}
        loadSettings={async () => ({
          ...catalogWithLimit(10_000),
          enabled_packs: ["software-delivery"],
        })}
      />,
    );
    await user.type(
      screen.getByLabelText(/message/i),
      "Design tests for mahmoudazaid/Kernector#293",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));
    await user.click(
      await screen.findByRole("button", { name: /start test design/i }),
    );
    return user;
  }

  it("prompts to connect GitHub with Documents link when not connected", async () => {
    await startTestDesignRejecting(
      new ApiError({
        status: 409,
        title: "GitHub not connected",
        detail: "GitHub is not connected.",
        code: "github_not_connected",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Connect GitHub in Documents, then try again/i,
    );
    const link = screen.getByRole("link", { name: /Documents/i });
    expect(link).toHaveAttribute("href", "/documents");
    expect(screen.getByRole("alert").textContent).not.toMatch(/private/i);
    expect(screen.getByRole("alert").textContent).not.toMatch(/not found/i);
  });

  it("prompts to reconnect GitHub with Documents link when reauth required", async () => {
    await startTestDesignRejecting(
      new ApiError({
        status: 409,
        title: "GitHub reauthorization required",
        detail: "GitHub authorization was revoked. Connect again.",
        code: "github_reauthorization_required",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Reconnect GitHub in Documents, then try again/i,
    );
    expect(screen.getByRole("link", { name: /Documents/i })).toHaveAttribute(
      "href",
      "/documents",
    );
  });

  it("keeps generic Start Test Design errors for unrelated failures", async () => {
    await startTestDesignRejecting(
      new ApiError({
        status: 422,
        title: "Validation error",
        detail: "The test-design request was invalid.",
        code: "validation_error",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /The test-design request was invalid/i,
    );
    expect(screen.queryByRole("link", { name: /Documents/i })).not.toBeInTheDocument();
  });

  it("shows Open Test Design outside the bubble when coverage is confirmed", async () => {
    const created = createConversation({
      title: "hitl-dest",
      messages: [
        {
          id: "a1",
          role: "assistant",
          content:
            "Coverage confirmed for mahmoudazaid/business-platform#83: 2 tests selected.",
          action: {
            kind: "open_workflow",
            workflow_id: "software-delivery.test-design",
            label: "Open Test Design",
            draft_id: "draft-hitl-1",
            source_locator: null,
          },
        },
        {
          id: "u1",
          role: "user",
          content: "export to google drive",
        },
        {
          id: "a2",
          role: "assistant",
          content:
            "I can export the selected test cases as Markdown to your Google Drive destination. Review the details and approve to continue.",
          pendingApproval: {
            approval_id: "appr-1",
            tool_name: "software_delivery.export_test_cases_google_drive",
            title: "Export test cases to Google Drive",
            summary:
              "Write a Markdown file with the selected Test Design titles.",
            status: "pending",
            destination_label: "Home",
            file_name: "issue-83-test-cases.md",
            selected_title_count: 2,
          },
        },
      ],
      draft: "",
    });

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={created.id}
        variant="conversation"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(
      await screen.findByRole("button", { name: /open test design/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /export test cases/i })).toBeInTheDocument();
    expect(screen.getByText("Home")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^change$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /approve/i })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /open destination picker/i }),
    ).not.toBeInTheDocument();
    expect(document.querySelector(".kern-dest-required")).toBeNull();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^change$/i }));
    expect(
      screen.getByRole("heading", { name: /choose export destination/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: /^test design$/i }),
    ).not.toBeInTheDocument();
  });

  it("offers Style SoftSelect on landing and omits response_style for Default", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue(SUCCESS);

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        variant="landing"
        ask={ask}
        loadSettings={stubSettings}
      />,
    );

    expect(screen.getByLabelText(/^style$/i)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /^style$/i })).toHaveTextContent(
      "Default",
    );

    await user.type(
      await screen.findByLabelText(/message/i),
      "What is the policy?",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));

    await waitFor(() => expect(ask).toHaveBeenCalled());
    const body = ask.mock.calls[0]?.[0]?.body;
    expect(body.runtime?.response_style).toBeUndefined();
    const created = listConversations()[0];
    expect(created?.responseStyle).toBe("default");
  });

  it("does not render Scope SoftSelect and omits scope from ask body", async () => {
    const user = userEvent.setup();
    const ask = vi.fn().mockResolvedValue(SUCCESS);

    render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        variant="landing"
        ask={ask}
        loadSettings={stubSettings}
      />,
    );

    expect(screen.queryByLabelText(/^scope$/i)).not.toBeInTheDocument();

    await user.type(
      await screen.findByLabelText(/message/i),
      "What is the policy?",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));

    await waitFor(() => expect(ask).toHaveBeenCalled());
    expect(ask.mock.calls[0]?.[0]?.body.scope).toBeUndefined();
  });

  it("falls back citation workspace_name to workspace_id", async () => {
    const ask = vi.fn().mockResolvedValue({
      ...SUCCESS,
      citations: [
        {
          source_id: "doc-ws",
          source_type: "pdf",
          quote: "cross-ws quote",
          chunk_index: 0,
          workspace_id: "ws-alpha",
          workspace_name: null,
        },
      ],
    });
    renderOpenConversation({ ask });
    const user = userEvent.setup();
    await user.type(
      await screen.findByLabelText(/message/i),
      "What is the policy?",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));
    await screen.findByText("Grounded answer from the corpus.");
    await user.click(screen.getByText(/Citations \(1\)/));
    expect(screen.getByText(/ws-alpha/)).toBeInTheDocument();
  });

  it("forwards conversation Style on ask and keeps an in-flight snapshot", async () => {
    const user = userEvent.setup();
    const pending: {
      resolve: ((value: ChatAskResponse) => void) | null;
    } = { resolve: null };
    const ask = vi.fn().mockImplementation(
      () =>
        new Promise<ChatAskResponse>((resolve) => {
          pending.resolve = resolve;
        }),
    );
    const { id } = renderOpenConversation({ ask });

    const style = await screen.findByRole("combobox", { name: /^style$/i });
    await user.click(style);
    await user.click(await screen.findByRole("option", { name: "Concise" }));
    expect(getConversation(id)?.responseStyle).toBe("concise");

    await user.type(
      await screen.findByLabelText(/message/i),
      "What is the policy?",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));

    await waitFor(() => expect(ask).toHaveBeenCalledTimes(1));
    expect(ask.mock.calls[0]?.[0]?.body.runtime?.response_style).toBe("concise");

    await user.click(screen.getByRole("combobox", { name: /^style$/i }));
    await user.click(await screen.findByRole("option", { name: "Formal" }));
    expect(getConversation(id)?.responseStyle).toBe("formal");
    expect(ask).toHaveBeenCalledTimes(1);
    expect(ask.mock.calls[0]?.[0]?.body.runtime?.response_style).toBe("concise");

    pending.resolve?.(SUCCESS);
    await screen.findByText("Grounded answer from the corpus.");
  });

  it("shows response_style in Run details when present", async () => {
    const ask = vi.fn().mockResolvedValue({
      ...SUCCESS,
      run: {
        ...(SUCCESS.run ?? {}),
        response_style: "formal",
      },
    });
    renderOpenConversation({ ask });
    const user = userEvent.setup();
    await user.type(
      await screen.findByLabelText(/message/i),
      "What is the policy?",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));
    await screen.findByText("Grounded answer from the corpus.");
    await user.click(screen.getByText(/Run details/));
    expect(screen.getByText(/Response style: formal/)).toBeInTheDocument();
  });

  it("does not leak Style across conversations", async () => {
    const user = userEvent.setup();
    const a = createConversation({
      title: "A",
      messages: [],
      draft: "",
      responseStyle: "friendly",
    });
    const b = createConversation({
      title: "B",
      messages: [],
      draft: "",
      responseStyle: "formal",
    });

    const { rerender } = render(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={a.id}
        variant="conversation"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(
      await screen.findByRole("combobox", { name: /^style$/i }),
    ).toHaveTextContent("Friendly");

    rerender(
      <ChatPanel
        apiBaseUrl="http://127.0.0.1:8000"
        conversationId={b.id}
        variant="conversation"
        ask={async () => SUCCESS}
        loadSettings={stubSettings}
      />,
    );

    expect(
      await screen.findByRole("combobox", { name: /^style$/i }),
    ).toHaveTextContent("Formal");
    expect(getConversation(a.id)?.responseStyle).toBe("friendly");
    expect(getConversation(b.id)?.responseStyle).toBe("formal");

    await user.click(screen.getByRole("combobox", { name: /^style$/i }));
    await user.click(await screen.findByRole("option", { name: "Concise" }));
    expect(getConversation(b.id)?.responseStyle).toBe("concise");
    expect(getConversation(a.id)?.responseStyle).toBe("friendly");
  });
});
