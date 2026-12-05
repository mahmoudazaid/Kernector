import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DocumentsPanel } from "@/components/documents/DocumentsPanel";
import { ApiError } from "@/lib/api/errors";
import type {
  CatalogDocumentResponse,
  CreatedDocumentResponse,
  DocumentListResponse,
  ListDocumentsOptions,
} from "@/lib/api/documents";
import type { RuntimeSettingsResponse } from "@/lib/api/settings";

vi.mock("@/lib/api/documents", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api/documents")>();
  return {
    ...actual,
    listDocumentChunks: vi.fn().mockResolvedValue({ chunks: [], has_more: false }),
  };
});

vi.mock("@/lib/api/connectors", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api/connectors")>();
  return {
    ...actual,
    getGoogleDriveStatus: vi.fn().mockResolvedValue({
      configured: false,
      available: true,
      connected: false,
      oauth_ready: true,
      account_email: null,
      document_count: 0,
      folder_count: null,
      last_sync: null,
      reauthorization_required: false,
    }),
    syncGoogleDrive: vi.fn(),
    disconnectGoogleDrive: vi.fn(),
    getGoogleDriveSelection: vi
      .fn()
      .mockResolvedValue({ folders: [], files: [] }),
    putGoogleDriveSelection: vi.fn(),
    listGoogleDriveItems: vi
      .fn()
      .mockResolvedValue({ items: [], next_page_token: null }),
    googleDriveOAuthStartUrl: (baseUrl: string) =>
      `${baseUrl.replace(/\/$/, "")}/api/v1/connectors/google-drive/oauth/start`,
    getGitHubStatus: vi.fn().mockResolvedValue({
      configured: false,
      available: true,
      connected: false,
      oauth_ready: true,
      account_login: null,
      document_count: 0,
      owner: null,
      repo: null,
      last_sync: null,
      reauthorization_required: false,
      connection_state: "disconnected",
    }),
    syncGitHub: vi.fn(),
    disconnectGitHub: vi.fn(),
    githubOAuthStartUrl: (baseUrl: string) =>
      `${baseUrl.replace(/\/$/, "")}/api/v1/connectors/github/oauth/start`,
    getJiraStatus: vi.fn().mockResolvedValue({
      mode: "cloud",
      available: true,
      oauth_ready: true,
      connected: false,
      account_name: null,
      site: null,
      project_keys: [],
      document_count: 0,
      last_sync: null,
      reauthorization_required: false,
      setup_required: false,
      connection_state: "disconnected",
      sync_scope: null,
    }),
    getJiraConfiguration: vi.fn().mockResolvedValue({
      edition: "cloud",
      base_url: null,
      version: 1,
      url_provenance: "hub_admin",
      http_grandfather_warning: false,
    }),
    putJiraConfiguration: vi.fn(),
    syncJira: vi.fn(),
    disconnectJira: vi.fn(),
  };
});

const SETTINGS: RuntimeSettingsResponse = {
  providers: ["openrouter"],
  default_provider: "openrouter",
  openrouter: { models: [], default_model: null },
  ollama: { default_base_url: null, default_model: null },
  model_settings: [],
  enabled_packs: [],
  short_term_memory_enabled: false,
  constraints: {
    max_input_length: 10_000,
    max_upload_bytes: 5_242_880,
    supported_upload_suffixes: [".md", ".txt", ".pdf", ".markdown"],
  },
};

const loadSettings = async () => SETTINGS;

function doc(
  overrides: Partial<CatalogDocumentResponse> = {},
): CatalogDocumentResponse {
  return {
    source_id: "src-1",
    source_type: "knowledge_document",
    file_name: "spec.md",
    title: "Spec",
    content_format: "markdown",
    status: "ready",
    created_at: "2026-09-05T09:12:44+00:00",
    updated_at: "2026-09-05T09:12:44+00:00",
    chunk_count: 7,
    has_error: false,
    error_summary: null,
    has_stored_content: true,
    ...overrides,
  };
}

function createdDoc(
  overrides: Partial<CreatedDocumentResponse> = {},
): CreatedDocumentResponse {
  return {
    ...doc(),
    ...overrides,
  };
}

function listResponse(
  documents: CatalogDocumentResponse[] = [doc()],
): DocumentListResponse {
  return { documents };
}

async function openDocumentsTab(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("tab", { name: /documents/i }));
}

async function openChunkSheet(
  user: ReturnType<typeof userEvent.setup>,
  rowName: RegExp | string,
) {
  await openDocumentsTab(user);
  await user.click(screen.getByRole("button", { name: rowName }));
  return screen.findByRole("dialog");
}

async function openUploadModal(user: ReturnType<typeof userEvent.setup>) {
  const addFiles = await screen.findByRole("button", { name: /add files/i });
  await waitFor(() => expect(addFiles).toBeEnabled());
  await user.click(addFiles);
}

describe("DocumentsPanel", () => {
  it("shows the brand loader while the catalog is loading", async () => {
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={() => new Promise(() => {})}
        loadSettings={loadSettings}
      />,
    );

    expect(
      screen.queryByRole("heading", { name: "Knowledge Hub" }),
    ).toBeNull();
    expect(
      await screen.findByRole("status"),
    ).toHaveTextContent(/loading documents/i);
    expect(document.querySelector('[aria-busy="true"]')).not.toBeNull();
    expect(document.querySelector(".kern-content-state")).not.toBeNull();
    expect(screen.queryByText(/loading uploaded documents/i)).toBeNull();
  });

  it("lists uploaded documents in a table", async () => {
    const list = vi.fn().mockResolvedValue(
      listResponse([
        doc(),
        doc({
          source_id: "src-2",
          file_name: "guide.txt",
          status: "failed",
          has_error: true,
          error_summary:
            "Ingestion failed for this document. Delete it and upload again.",
        }),
      ]),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={loadSettings}
      />,
    );

    const user = userEvent.setup();
    await openDocumentsTab(user);
    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(screen.getByText("spec.md")).toBeInTheDocument();
    expect(screen.getByText("guide.txt")).toBeInTheDocument();
    expect(screen.getByText("failed")).toHaveClass("kern-doc-failed");
    const row = screen.getByText("spec.md").closest("tr");
    expect(row?.querySelector('time[dateTime="2026-09-05T09:12:44+00:00"]')).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: /^created$/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^updated$/i })).toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
    expect(screen.queryByTestId("document-timestamps")).not.toBeInTheDocument();
    expect(screen.queryByText(/source id/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^copy$/i })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^replace$/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/replacement file/i)).not.toBeInTheDocument();
  });

  it("shows created and updated timestamps in table columns", async () => {
    const list = vi.fn().mockResolvedValue(
      listResponse([
        doc({
          created_at: "2026-09-05T09:12:44+00:00",
          updated_at: "2026-09-10T12:00:00+00:00",
        }),
      ]),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={loadSettings}
      />,
    );

    const user = userEvent.setup();
    await openDocumentsTab(user);
    const row = (await screen.findByText("spec.md")).closest("tr");
    expect(row?.querySelector('time[dateTime="2026-09-05T09:12:44+00:00"]')).toBeTruthy();
    expect(row?.querySelector('time[dateTime="2026-09-10T12:00:00+00:00"]')).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: /^created$/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^updated$/i })).toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
    expect(screen.queryByText(/^source id$/i)).not.toBeInTheDocument();
  });

  it("shows empty catalog copy including seed-corpus note", async () => {
    const list = vi.fn().mockResolvedValue(listResponse([]));
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={loadSettings}
      />,
    );

    expect(
      await screen.findByText(/no uploaded documents yet/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/seed-corpus/i)).toBeInTheDocument();
  });

  it("keeps the panel when listing fails", async () => {
    const list = vi.fn().mockRejectedValue(
      new ApiError({
        status: 500,
        title: "Operational error",
        detail: "Something went wrong while processing your request.",
        code: "operational_error",
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={loadSettings}
      />,
    );

    expect(
      await screen.findByText(/something went wrong while processing/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Knowledge Hub" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /add files/i }),
    ).toBeInTheDocument();
  });

  it("keeps upload enabled after a transient list failure once settings constraints were loaded", async () => {
    const user = userEvent.setup();
    const list = vi
      .fn()
      .mockResolvedValueOnce(listResponse([doc()]))
      .mockRejectedValueOnce(
        new ApiError({
          status: 500,
          title: "Operational error",
          detail: "Something went wrong while processing your request.",
          code: "operational_error",
        }),
      );
    const upload = vi.fn().mockResolvedValue(doc({ source_id: "new-id" }));
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    await screen.findByText("spec.md");
    await openUploadModal(user);
    const file = new File(["# hello"], "spec.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    expect(
      await screen.findByText(/something went wrong while processing/i),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /sources/i }));
    await openUploadModal(user);
    expect(screen.getByLabelText(/document file/i)).toBeEnabled();
  });

  it("uploads a new document and never treats file name as identity", async () => {
    const user = userEvent.setup();
    const list = vi
      .fn()
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([doc({ source_id: "new-id" })]));
    const upload = vi.fn().mockResolvedValue(doc({ source_id: "new-id" }));
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    await screen.findByText(/no uploaded documents yet/i);
    await openUploadModal(user);
    const file = new File(["# hello"], "spec.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    expect(upload).toHaveBeenCalledWith(
      expect.objectContaining({
        baseUrl: "http://api.test",
        file,
      }),
    );
    expect(await screen.findByText(/uploaded spec\.md/i)).toBeInTheDocument();
  });

  it("dismisses the upload dialog and shows a card loader while uploading", async () => {
    const user = userEvent.setup();
    let resolveUpload: (value: CreatedDocumentResponse) => void = () => {};
    const upload = vi.fn(
      () =>
        new Promise<CreatedDocumentResponse>((resolve) => {
          resolveUpload = resolve;
        }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([]))}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    await openUploadModal(user);
    const file = new File(["# hello"], "spec.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    expect(
      screen.queryByRole("heading", { name: /upload files/i }),
    ).not.toBeInTheDocument();
    const card = screen
      .getByRole("heading", { name: "File uploads" })
      .closest("article");
    expect(card).toHaveAttribute("aria-busy", "true");
    const overlay = screen
      .getByText(/uploading files/i)
      .closest(".kern-source-busy-overlay");
    expect(overlay).toBeInTheDocument();
    expect(overlay?.querySelector(".kern-loader-mark")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /add files/i })).toBeDisabled();

    resolveUpload(createdDoc({ source_id: "new-id" }));
    expect(await screen.findByText(/uploaded spec\.md/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText(/uploading files/i)).not.toBeInTheDocument();
    });
    expect(
      screen.queryByRole("heading", { name: /upload files/i }),
    ).not.toBeInTheDocument();
  });

  it("reopens the upload dialog with the same file after a failed upload", async () => {
    const user = userEvent.setup();
    const upload = vi.fn().mockRejectedValue(
      new ApiError({
        status: 500,
        title: "Upload failed",
        detail: "The document upload failed.",
        code: "document_upload_failed",
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([]))}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    await openUploadModal(user);
    const file = new File(["# hello"], "spec.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    const dialog = await screen.findByRole("dialog");
    const alert = await within(dialog).findByRole("alert");
    expect(dialog.contains(alert)).toBe(true);
    expect(alert).toHaveTextContent(/document upload failed/i);
    expect(dialog).toHaveAttribute("aria-describedby", "hub-upload-error");
    expect(screen.getByText(/selected: spec\.md/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Upload$/i })).toBeEnabled();
  });

  it("keeps the selected file and offers Cancel / Keep Both on duplicate_content without Replace", async () => {
    const user = userEvent.setup();
    const upload = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError({
          status: 409,
          title: "Duplicate content",
          detail: "This file matches an existing document in the workspace.",
          code: "duplicate_content",
          candidates: [
            {
              source_id: "existing-upload",
              source_type: "knowledge_document",
              file_name: "spec.md",
              updated_at: "2026-08-28T12:00:00+00:00",
            },
            {
              source_id: "drive-1",
              source_type: "google_drive",
              file_name: "spec.md",
              updated_at: "2026-08-28T12:00:00+00:00",
            },
          ],
        }),
      )
      .mockResolvedValueOnce(
        doc({ source_id: "kept-separate", file_name: "spec.md" }),
      );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([]))}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    await openUploadModal(user);
    const file = new File(["# hello"], "spec.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(/matches an existing document/i),
    ).toBeInTheDocument();
    expect(
      dialog.querySelector(".kern-documents-duplicate-selected"),
    ).toHaveTextContent("spec.md");
    expect(
      within(dialog).getByRole("button", { name: /^cancel$/i }),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByRole("button", { name: /^replace$/i }),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: /^keep both$/i }),
    ).toBeInTheDocument();
    expect(
      within(dialog).getAllByRole("button", { name: /open existing/i }),
    ).toHaveLength(2);
    expect(within(dialog).getByText(/File upload ·/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Google Drive ·/)).toBeInTheDocument();

    await user.click(
      within(dialog).getByRole("button", {
        name: /^keep both$/i,
      }),
    );

    await waitFor(() => {
      expect(upload).toHaveBeenLastCalledWith(
        expect.objectContaining({ onDuplicate: "keep_separate" }),
      );
    });
  });

  it("opens the existing upload in the chunks preview from the duplicate Open action", async () => {
    const user = userEvent.setup();
    const listChunks = vi.fn().mockResolvedValue({
      chunks: [
        {
          index: 0,
          content: "Mahmoud Abuzaid Senior QA Engineer",
          source_id: "existing-upload",
          source_type: "knowledge_document",
          title: "Resume",
          provider: "upload",
          content_format: "pdf",
          extra: {},
        },
      ],
      has_more: false,
    });
    const upload = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "Duplicate content",
        detail: "This file matches an existing document in the workspace.",
        code: "duplicate_content",
        candidates: [
          {
            source_id: "existing-upload",
            source_type: "knowledge_document",
            file_name: "Mahmoud_Abuzaid_Otera_Senior_QA_Engineer.pdf",
            updated_at: "2026-12-05T12:55:00+00:00",
          },
        ],
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({
              source_id: "existing-upload",
              file_name: "Mahmoud_Abuzaid_Otera_Senior_QA_Engineer.pdf",
              content_format: "pdf",
              chunk_count: 19,
              has_stored_content: true,
            }),
          ]),
        )}
        listChunks={listChunks}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    await openUploadModal(user);
    const file = new File(["%PDF"], "Mahmoud_Abuzaid_Otera_Senior_QA_Engineer.pdf", {
      type: "application/pdf",
    });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    const uploadDialog = await screen.findByRole("dialog");
    await user.click(
      within(uploadDialog).getByRole("button", {
        name: /open existing Mahmoud_Abuzaid_Otera_Senior_QA_Engineer\.pdf/i,
      }),
    );

    const sheet = await screen.findByRole("dialog");
    expect(
      within(sheet).getByText("Mahmoud_Abuzaid_Otera_Senior_QA_Engineer.pdf"),
    ).toBeInTheDocument();
    expect(
      await within(sheet).findByText(/Mahmoud Abuzaid Senior QA Engineer/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/PDF preview is not shown inline/i),
    ).not.toBeInTheDocument();
    expect(listChunks).toHaveBeenCalledWith(
      expect.objectContaining({ sourceId: "existing-upload" }),
    );
  });

  it("does not show unrelated feedback errors inside the upload dialog", async () => {
    const user = userEvent.setup();
    const remove = vi.fn().mockRejectedValue(
      new ApiError({
        status: 500,
        title: "Delete failed",
        detail: "The document operation failed.",
        code: "document_operation_failed",
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        remove={remove}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    await user.click(screen.getByRole("button", { name: /delete spec\.md/i }));
    const deleteDialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    await user.click(
      within(deleteDialog).getByRole("button", { name: /^delete$/i }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /document operation failed/i,
    );

    await user.click(screen.getByRole("tab", { name: /sources/i }));
    await openUploadModal(user);
    const dialog = screen.getByRole("dialog");
    expect(dialog.querySelector('[role="alert"]')).toBeNull();
    expect(screen.queryByText(/document operation failed/i)).toBeNull();
  });

  it("routes confirmed version replacement through updateVersion", async () => {
    const user = userEvent.setup();
    const file = new File(["# v2"], "spec.md", { type: "text/markdown" });
    const upload = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "Possible document version",
        detail:
          "A document with the same file name already exists. Choose replace existing version, keep as separate, or cancel.",
        code: "version_candidates",
        candidates: [
          {
            source_id: "src-1",
            source_type: "knowledge_document",
            file_name: "spec.md",
            updated_at: "2026-08-28T12:00:00+00:00",
          },
        ],
      }),
    );
    const updateVersion = vi
      .fn()
      .mockResolvedValue(doc({ file_name: "spec.md", source_id: "src-1" }));
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        upload={upload}
        updateVersion={updateVersion}
        loadSettings={loadSettings}
      />,
    );

    await openUploadModal(user);
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByRole("button", { name: /^cancel$/i }),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: /^keep both$/i }),
    ).toBeInTheDocument();
    await user.click(
      within(dialog).getByRole("button", {
        name: /replace existing spec\.md updated/i,
      }),
    );

    expect(updateVersion).toHaveBeenCalledWith(
      expect.objectContaining({
        sourceId: "src-1",
        file,
      }),
    );
    expect(
      await screen.findByText(/updated spec\.md/i),
    ).toBeInTheDocument();
  });

  it("targets the chosen row when version_candidates lists multiple uploads", async () => {
    const user = userEvent.setup();
    const file = new File(["# v3"], "spec.md", { type: "text/markdown" });
    const upload = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "Possible document version",
        detail: "A document with the same file name already exists.",
        code: "version_candidates",
        candidates: [
          {
            source_id: "src-1",
            source_type: "knowledge_document",
            file_name: "spec.md",
            updated_at: "2026-08-28T12:00:00+00:00",
          },
          {
            source_id: "src-2",
            source_type: "knowledge_document",
            file_name: "spec.md",
            updated_at: "2026-08-29T12:00:00+00:00",
          },
        ],
      }),
    );
    const updateVersion = vi
      .fn()
      .mockResolvedValue(doc({ file_name: "spec.md", source_id: "src-2" }));
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([]))}
        upload={upload}
        updateVersion={updateVersion}
        loadSettings={loadSettings}
      />,
    );

    await openUploadModal(user);
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    const dialog = await screen.findByRole("dialog");
    const replaceButtons = within(dialog).getAllByRole("button", {
      name: /replace existing spec\.md updated/i,
    });
    expect(replaceButtons).toHaveLength(2);
    const label0 = replaceButtons[0]!.getAttribute("aria-label");
    const label1 = replaceButtons[1]!.getAttribute("aria-label");
    expect(label0).toMatch(/Replace existing spec\.md updated /);
    expect(label1).toMatch(/Replace existing spec\.md updated /);
    expect(label0).not.toEqual(label1);
    await user.click(replaceButtons[1]!);

    expect(updateVersion).toHaveBeenCalledWith(
      expect.objectContaining({
        sourceId: "src-2",
        file,
      }),
    );
  });

  it("deletes from a row action after confirmation", async () => {
    const user = userEvent.setup();
    const list = vi
      .fn()
      .mockResolvedValueOnce(listResponse([doc()]))
      .mockResolvedValueOnce(listResponse([]));
    const remove = vi.fn().mockResolvedValue(undefined);
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        remove={remove}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    expect(
      screen.queryByRole("checkbox", {
        name: /i confirm deletion of this document/i,
      }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /delete spec\.md/i }));

    const dialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    expect(dialog).toHaveTextContent(/cannot be undone/i);
    expect(dialog).toHaveTextContent(/Delete “spec.md”\?/i);
    expect(dialog).not.toHaveTextContent(/src-1/);
    await user.click(within(dialog).getByRole("button", { name: /^delete$/i }));

    expect(remove).toHaveBeenCalledWith(
      expect.objectContaining({ sourceId: "src-1" }),
    );
    expect(
      await screen.findByText(/deleted “spec\.md”/i),
    ).toBeInTheDocument();
  });

  it("formats GitHub delete confirms without raw repo:path source ids", async () => {
    const user = userEvent.setup();
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({
              source_id:
                "mahmoudazaid/Kernector:.agents/skills/fastapi/references/dependencies.md",
              source_type: "github",
              file_name: "dependencies.md",
            }),
          ]),
        )}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    expect(await screen.findByText("dependencies.md")).toBeInTheDocument();
    expect(
      screen.queryByText(
        "mahmoudazaid/Kernector · .agents/skills/fastapi/references/dependencies.md",
      ),
    ).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: /delete dependencies\.md/i }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    expect(dialog).toHaveTextContent(
      /Delete “dependencies\.md” from mahmoudazaid\/Kernector \(\.agents\/skills\/fastapi\/references\/dependencies\.md\)\?/,
    );
    expect(dialog).not.toHaveTextContent(/Kernector:\.agents/);
  });

  it("shows GitHub document title and Source without opaque node id subtitle", async () => {
    const user = userEvent.setup();
    const nodeId = "I_kwDOSmbiXM8AAAABKc3jmg";
    const remove = vi.fn().mockResolvedValue(undefined);
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({
              source_id: `issue:${nodeId}`,
              source_type: "github",
              file_name: "Fix login timeout",
              title: "Fix login timeout",
            }),
          ]),
        )}
        remove={remove}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    const table = await screen.findByRole("table");
    expect(within(table).getByText("Fix login timeout")).toBeInTheDocument();
    expect(within(table).getByText("GitHub")).toBeInTheDocument();
    expect(within(table).queryByText(nodeId)).not.toBeInTheDocument();
    expect(
      within(table).queryByText(`issue · ${nodeId}`),
    ).not.toBeInTheDocument();
    expect(
      within(table).queryByText(`issue:${nodeId}`),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(nodeId)).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: /delete Fix login timeout/i }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    expect(dialog).toHaveTextContent(/Delete “Fix login timeout”\?/i);
    expect(dialog).not.toHaveTextContent(nodeId);
    await user.click(within(dialog).getByRole("button", { name: /^delete$/i }));
    expect(remove).toHaveBeenCalledWith(
      expect.objectContaining({ sourceId: `issue:${nodeId}` }),
    );
  });

  it("does not render UUID-based uploaded document ids in the Document cell", async () => {
    const user = userEvent.setup();
    const uploadId = "a1b2c3d4-e5f6-7890-abcd-ef1234567890";
    const remove = vi.fn().mockResolvedValue(undefined);
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({
              source_id: uploadId,
              source_type: "knowledge_document",
              file_name: "notes.md",
            }),
          ]),
        )}
        remove={remove}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    const table = await screen.findByRole("table");
    expect(within(table).getByText("notes.md")).toBeInTheDocument();
    expect(within(table).getByText("File upload")).toBeInTheDocument();
    expect(within(table).queryByText(uploadId)).not.toBeInTheDocument();
    expect(screen.queryByText(uploadId)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /delete notes\.md/i }));
    const dialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    expect(dialog).not.toHaveTextContent(uploadId);
    await user.click(within(dialog).getByRole("button", { name: /^delete$/i }));
    expect(remove).toHaveBeenCalledWith(
      expect.objectContaining({ sourceId: uploadId }),
    );
  });

  it("does not delete when row confirmation is cancelled", async () => {
    const user = userEvent.setup();
    const list = vi.fn().mockResolvedValue(listResponse([doc()]));
    const remove = vi.fn().mockResolvedValue(undefined);
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        remove={remove}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    await user.click(screen.getByRole("button", { name: /delete spec\.md/i }));

    const dialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    await user.click(within(dialog).getByRole("button", { name: /cancel/i }));

    expect(remove).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("clears stale page feedback when opening delete confirm, restores opener on Escape", async () => {
    const user = userEvent.setup();
    const remove = vi.fn().mockRejectedValue(
      new ApiError({
        status: 500,
        title: "Delete failed",
        detail: "The document operation failed.",
        code: "document_operation_failed",
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        remove={remove}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    const deleteButton = screen.getByRole("button", {
      name: /delete spec\.md/i,
    });
    await user.click(deleteButton);
    const failDialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    await user.click(
      within(failDialog).getByRole("button", { name: /^delete$/i }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /document operation failed/i,
    );

    await user.click(deleteButton);
    expect(screen.queryByRole("alert")).toBeNull();
    await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(document.activeElement).toBe(deleteButton);
  });

  it("focuses the page alert after a failed delete", async () => {
    const user = userEvent.setup();
    const remove = vi.fn().mockRejectedValue(
      new ApiError({
        status: 500,
        title: "Delete failed",
        detail: "The document operation failed.",
        code: "document_operation_failed",
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        remove={remove}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    await user.click(screen.getByRole("button", { name: /delete spec\.md/i }));
    const failDialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    await user.click(
      within(failDialog).getByRole("button", { name: /^delete$/i }),
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/document operation failed/i);
    expect(document.activeElement).toBe(alert);

    await user.click(screen.getByRole("tab", { name: /sources/i }));
    const addFiles = screen.getByRole("button", { name: /add files/i });
    await user.click(addFiles);
    await screen.findByRole("dialog");
    expect(screen.queryByText(/document operation failed/i)).toBeNull();
    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(document.activeElement).toBe(addFiles);
  });

  it("clears stale page feedback when opening the Drive picker", async () => {
    const user = userEvent.setup();
    const remove = vi.fn().mockRejectedValue(
      new ApiError({
        status: 500,
        title: "Delete failed",
        detail: "The document operation failed.",
        code: "document_operation_failed",
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        remove={remove}
        loadSettings={loadSettings}
        getDriveStatus={async () => ({
          configured: false,
          available: true,
          connected: true,
          oauth_ready: true,
          account_email: "ada@example.com",
          document_count: 0,
          folder_count: 0,
          last_sync: null,
          reauthorization_required: false,
          setup_required: false,
          connection_state: "ready",
          sync_scope: "1 folder",
        })}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    await user.click(screen.getByRole("button", { name: /delete spec\.md/i }));
    const failDialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    await user.click(
      within(failDialog).getByRole("button", { name: /^delete$/i }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /document operation failed/i,
    );

    await user.click(screen.getByRole("tab", { name: /sources/i }));
    await user.click(await screen.findByRole("button", { name: /^browse$/i }));

    await screen.findByRole("dialog");
    expect(
      screen.queryByText(/document operation failed/i),
    ).not.toBeInTheDocument();
  });

  it("shows failed status in the table without a lower details card", async () => {
    const user = userEvent.setup();
    const list = vi.fn().mockResolvedValue(
      listResponse([
        doc({
          status: "failed",
          has_error: true,
          error_summary:
            "Ingestion failed for this document. Delete it and upload again.",
        }),
      ]),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    const table = await screen.findByRole("table");
    expect(within(table).getByText("failed")).toHaveClass("kern-doc-failed");
    expect(
      screen.queryByText(/ingestion failed for this document/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
  });

  it("shows Drive failed files with Google Drive source in the table", async () => {
    const list = vi.fn().mockResolvedValue(
      listResponse([
        doc({
          source_id: "file-9",
          source_type: "google_drive",
          file_name: "guide.md",
          status: "failed",
          has_error: true,
          error_summary:
            "This Google Drive file could not be indexed. Sync again or remove it in Browse.",
        }),
      ]),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={loadSettings}
      />,
    );

    const user = userEvent.setup();
    await openDocumentsTab(user);
    const table = await screen.findByRole("table");
    expect(within(table).getByText("guide.md")).toBeInTheDocument();
    expect(within(table).getByText("Google Drive")).toBeInTheDocument();
    expect(within(table).getByText("failed")).toHaveClass("kern-doc-failed");
    expect(
      screen.queryByText(
        /this google drive file could not be indexed\. sync again or remove it in browse\./i,
      ),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
  });

  it("shows unavailable state when the backend cannot be reached", async () => {
    const list = vi.fn().mockRejectedValue(ApiError.generic(0));
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={loadSettings}
      />,
    );

    expect(
      await screen.findByRole("heading", { name: /backend unavailable/i }),
    ).toBeInTheDocument();
    const retry = screen.getByRole("button", { name: /^retry$/i });
    expect(retry.closest(".kern-content-state")).not.toBeNull();
    expect(retry.closest(".kern-state")).not.toBeNull();
  });

  it("keeps two uploads of the same file name as separate rows after refresh", async () => {
    const user = userEvent.setup();
    const list = vi
      .fn()
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(
        listResponse([
          doc({ source_id: "id-a", file_name: "dup.md" }),
          doc({ source_id: "id-b", file_name: "dup.md" }),
        ]),
      );
    const upload = vi
      .fn()
      .mockResolvedValue(doc({ source_id: "id-a", file_name: "dup.md" }));
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    await screen.findByText(/no uploaded documents yet/i);
    await openUploadModal(user);
    const file = new File(["a"], "dup.md");
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    const table = await screen.findByRole("table");
    expect(within(table).getAllByText("dup.md")).toHaveLength(2);
    expect(within(table).queryByText("id-a")).not.toBeInTheDocument();
    expect(within(table).queryByText("id-b")).not.toBeInTheDocument();
  });

  it("surfaces a settings-fetch failure, disables upload, and recovers on retry", async () => {
    const user = userEvent.setup();
    const list = vi.fn().mockResolvedValue(listResponse([doc()]));
    const failingLoadSettings = vi
      .fn()
      .mockRejectedValueOnce(new Error("settings down"))
      .mockResolvedValueOnce(SETTINGS);

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={failingLoadSettings}
      />,
    );

    await screen.findByText("spec.md");
    expect(
      await screen.findByText(/settings catalog unavailable/i),
    ).toBeInTheDocument();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /add files/i })).toBeDisabled();
    await openDocumentsTab(user);
    expect(screen.queryByLabelText(/replacement file/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^retry$/i }));

    await user.click(screen.getByRole("tab", { name: /sources/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /add files/i })).toBeEnabled();
    });
    expect(
      screen.queryByText(/settings catalog unavailable/i),
    ).not.toBeInTheDocument();
    expect(failingLoadSettings).toHaveBeenCalledTimes(2);
    expect(list).toHaveBeenCalledTimes(1);
  });

  it("retries only settings when the document list is healthy", async () => {
    const user = userEvent.setup();
    const list = vi.fn().mockResolvedValue(listResponse([doc()]));
    const failingLoadSettings = vi
      .fn()
      .mockRejectedValueOnce(new Error("settings down"))
      .mockResolvedValueOnce(SETTINGS);

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={failingLoadSettings}
      />,
    );

    await screen.findByText("spec.md");
    expect(
      await screen.findByText(/settings catalog unavailable/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^retry$/i }));

    await waitFor(() => {
      expect(
        screen.queryByText(/settings catalog unavailable/i),
      ).not.toBeInTheDocument();
    });
    expect(screen.getByText("spec.md")).toBeInTheDocument();
    expect(failingLoadSettings).toHaveBeenCalledTimes(2);
    expect(list).toHaveBeenCalledTimes(1);
  });

  it("retries only the document list when settings are healthy", async () => {
    const user = userEvent.setup();
    const list = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError({
          status: 500,
          title: "Operational error",
          detail: "Something went wrong while processing your request.",
          code: "operational_error",
        }),
      )
      .mockResolvedValueOnce(listResponse([doc()]));
    const healthyLoadSettings = vi.fn().mockResolvedValue(SETTINGS);

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={healthyLoadSettings}
      />,
    );

    expect(
      await screen.findByText(/something went wrong while processing/i),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /add files/i })).toBeEnabled();
    });

    await user.click(screen.getByRole("button", { name: /^retry$/i }));

    expect(await screen.findByText("spec.md")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /add files/i })).toBeEnabled();
    expect(
      screen.queryByText(/settings catalog unavailable/i),
    ).not.toBeInTheDocument();
    expect(healthyLoadSettings).toHaveBeenCalledTimes(1);
    expect(list).toHaveBeenCalledTimes(2);
  });

  it("keeps the retry callout visible while settings reload", async () => {
    const user = userEvent.setup();
    let finishReload: (value: RuntimeSettingsResponse) => void = () => {
      throw new Error("reload was not started");
    };
    const loadSettings = vi
      .fn()
      .mockRejectedValueOnce(new Error("settings down"))
      .mockImplementationOnce(
        () =>
          new Promise<RuntimeSettingsResponse>((resolve) => {
            finishReload = resolve;
          }),
      );

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        loadSettings={loadSettings}
      />,
    );

    expect(
      await screen.findByText(/settings catalog unavailable/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^retry$/i }));

    expect(
      await screen.findByRole("button", { name: /^checking/i }),
    ).toBeDisabled();
    expect(
      screen.getByText(/settings catalog unavailable/i).closest('[role="alert"]'),
    ).toHaveTextContent(/settings catalog unavailable/i);

    finishReload(SETTINGS);

    await waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /add files/i })).toBeEnabled();
  });

  it("leaves document retry enabled while settings are still loading", async () => {
    const list = vi.fn().mockRejectedValue(
      new ApiError({
        status: 500,
        title: "Operational error",
        detail: "Something went wrong while processing your request.",
        code: "operational_error",
      }),
    );
    const pendingSettings = vi.fn(
      () => new Promise<RuntimeSettingsResponse>(() => {}),
    );

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={pendingSettings}
      />,
    );

    expect(
      await screen.findByText(/something went wrong while processing/i),
    ).toBeInTheDocument();
    const retry = screen.getByRole("button", { name: /^retry$/i });
    expect(retry).toBeEnabled();
    expect(retry).toHaveTextContent(/^Retry$/);
  });

  it("ignores a stale document list response after a newer refresh", async () => {
    const user = userEvent.setup();
    let rejectRetry: (error: unknown) => void = () => {
      throw new Error("retry was not started");
    };
    const list = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError({
          status: 500,
          title: "Operational error",
          detail: "Something went wrong while processing your request.",
          code: "operational_error",
        }),
      )
      .mockImplementationOnce(
        () =>
          new Promise<DocumentListResponse>((_resolve, reject) => {
            rejectRetry = reject;
          }),
      )
      .mockResolvedValueOnce(listResponse([doc()]));
    const upload = vi.fn().mockResolvedValue(doc());

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    expect(
      await screen.findByText(/something went wrong while processing/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^retry$/i }));
    expect(
      await screen.findByRole("button", { name: /^checking/i }),
    ).toBeDisabled();

    await openUploadModal(user);
    const file = new File(["# hello"], "spec.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    expect(await screen.findByText("spec.md")).toBeInTheDocument();
    expect(
      screen.queryByText(/something went wrong while processing/i),
    ).not.toBeInTheDocument();

    rejectRetry(
      new ApiError({
        status: 500,
        title: "Operational error",
        detail: "Something went wrong while processing your request.",
        code: "operational_error",
      }),
    );

    await waitFor(() => {
      expect(list).toHaveBeenCalledTimes(3);
    });
    expect(list.mock.calls[1][0].signal?.aborted).toBe(true);
    expect(screen.getByText("spec.md")).toBeInTheDocument();
    expect(
      screen.queryByText(/something went wrong while processing/i),
    ).not.toBeInTheDocument();
  });

  it("cancels an in-flight document list on unmount", async () => {
    const list = vi.fn(
      (_options: ListDocumentsOptions) =>
        new Promise<DocumentListResponse>(() => {}),
    );

    const { unmount } = render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        loadSettings={loadSettings}
      />,
    );

    await waitFor(() => {
      expect(list).toHaveBeenCalledTimes(1);
    });
    const signal = list.mock.calls[0][0].signal;
    expect(signal?.aborted).toBe(false);

    unmount();

    expect(signal?.aborted).toBe(true);
  });

  it("leaves unavailable retry enabled while settings are still loading", async () => {
    const pendingSettings = vi.fn(
      () => new Promise<RuntimeSettingsResponse>(() => {}),
    );

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockRejectedValue(ApiError.generic(0))}
        loadSettings={pendingSettings}
      />,
    );

    expect(
      await screen.findByRole("heading", { name: /backend unavailable/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^retry$/i })).toBeEnabled();
  });

  it("filters the catalog with SoftSelect instead of a native select", async () => {
    const user = userEvent.setup();
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    expect(document.querySelector("select")).toBeNull();
    expect(
      screen.getByRole("combobox", { name: /^source$/i }),
    ).toHaveTextContent("All sources");
    expect(
      screen.getByRole("searchbox", { name: /^search$/i }),
    ).toBeInTheDocument();
  });

  it("lists Google Drive documents in the shared catalog", async () => {
    const user = userEvent.setup();
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc(),
            doc({
              source_id: "drive-1",
              source_type: "google_drive",
              file_name: "Mieterselbtstauskunft",
            }),
          ]),
        )}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    const table = await screen.findByRole("table");
    expect(
      within(table).getByText("Mieterselbtstauskunft"),
    ).toBeInTheDocument();
    expect(within(table).getByText("Google Drive")).toBeInTheDocument();
    expect(within(table).getByText("File upload")).toBeInTheDocument();
    expect(
      within(table).getByRole("button", {
        name: /delete mieterselbtstauskunft/i,
      }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("combobox", { name: /^source$/i }));
    await user.click(screen.getByRole("option", { name: "Google Drive" }));
    expect(screen.getByText("Mieterselbtstauskunft")).toBeInTheDocument();
    expect(screen.queryByText("spec.md")).not.toBeInTheDocument();
    await user.click(
      within(table).getByRole("button", {
        name: /^mieterselbtstauskunft$/i,
      }),
    );
    const sheet = await screen.findByRole("dialog");
    expect(
      within(sheet).getByRole("heading", { name: "Mieterselbtstauskunft" }),
    ).toBeInTheDocument();
    expect(
      await within(sheet).findByText(/no stored chunks for this document/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^replace$/i }),
    ).not.toBeInTheDocument();
  });

  it("keeps the results shell when the current row is filtered out", async () => {
    const user = userEvent.setup();
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc(),
            doc({
              source_id: "drive-1",
              source_type: "google_drive",
              file_name: "Mieterselbtstauskunft",
            }),
          ]),
        )}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    const results = await screen.findByTestId("documents-results");
    await screen.findByText("spec.md");
    await user.click(screen.getByRole("combobox", { name: /^source$/i }));
    await user.click(screen.getByRole("option", { name: "Google Drive" }));
    expect(within(results).getByText("Mieterselbtstauskunft")).toBeInTheDocument();
    expect(screen.queryByText(/select a document to (see|view) details/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
    expect(screen.getByTestId("documents-results")).toBe(results);
  });

  it("deletes a Google Drive document from the catalog", async () => {
    const user = userEvent.setup();
    const remove = vi.fn().mockResolvedValue(undefined);
    const list = vi
      .fn()
      .mockResolvedValueOnce(
        listResponse([
          doc({
            source_id: "drive-1",
            source_type: "google_drive",
            file_name: "notes.md",
          }),
        ]),
      )
      .mockResolvedValueOnce(listResponse([]));
    const getDriveStatus = vi.fn().mockResolvedValue({
      configured: false,
      available: true,
      connected: true,
      oauth_ready: true,
      account_email: "ada@example.com",
      document_count: 1,
      folder_count: 0,
      last_sync: null,
      reauthorization_required: false,
      setup_required: false,
      connection_state: "ready",
      sync_scope: "1 file",
    });

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        remove={remove}
        loadSettings={loadSettings}
        getDriveStatus={getDriveStatus}
      />,
    );

    await openDocumentsTab(user);
    await user.click(
      await screen.findByRole("button", { name: /delete notes\.md/i }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    await user.click(within(dialog).getByRole("button", { name: /^delete$/i }));

    expect(remove).toHaveBeenCalledWith(
      expect.objectContaining({ sourceId: "drive-1" }),
    );
    await waitFor(() => {
      expect(getDriveStatus.mock.calls.length).toBeGreaterThan(1);
    });
  });

  it("counts only file uploads on the File uploads card", async () => {
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc(),
            doc({
              source_id: "drive-1",
              source_type: "google_drive",
              file_name: "notes.md",
            }),
          ]),
        )}
        loadSettings={loadSettings}
      />,
    );

    const card = (
      await screen.findByRole("heading", { name: "File uploads" })
    ).closest("article");
    expect(card?.querySelector(".kern-source-metrics")).toHaveTextContent(
      /documents\s*1/i,
    );
    expect(card?.querySelector("time")).toHaveAttribute(
      "dateTime",
      "2026-09-05T09:12:44+00:00",
    );
    expect(screen.getByRole("tab", { name: /documents/i })).toHaveTextContent(
      "2",
    );
  });

  it("renders File uploads as a full-width connected source", async () => {
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([]))}
        loadSettings={loadSettings}
      />,
    );

    expect(
      await screen.findByRole("heading", { name: "File uploads" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Latest upload")).toBeInTheDocument();
    expect(screen.getByText("None yet")).toBeInTheDocument();
    const card = screen
      .getByRole("heading", { name: "File uploads" })
      .closest("article");
    expect(card?.parentElement).toHaveClass("kern-source-grid");
    expect(
      card?.querySelector(".kern-source-metrics")?.lastElementChild,
    ).toHaveTextContent(/latest upload/i);
  });

  it("keeps Google Drive under Available connectors before authorization", async () => {
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        canManageConnectors
        list={vi.fn().mockResolvedValue(listResponse([]))}
        loadSettings={loadSettings}
        getDriveStatus={async () => ({
          configured: false,
          available: true,
          connected: false,
          oauth_ready: true,
          account_email: null,
          document_count: 0,
          folder_count: null,
          last_sync: null,
          reauthorization_required: false,
          setup_required: false,
          connection_state: "disconnected",
          sync_scope: null,
        })}
      />,
    );

    const connectLinks = await screen.findAllByRole("link", {
      name: /^connect$/i,
    });
    const driveConnect = connectLinks.find((link) =>
      link
        .getAttribute("href")
        ?.includes("/api/v1/connectors/google-drive/oauth/start"),
    );
    expect(driveConnect).toBeDefined();
    expect(driveConnect).toHaveAttribute(
      "href",
      "http://api.test/api/v1/connectors/google-drive/oauth/start",
    );
    const available = screen.getByRole("heading", {
      name: "Available connectors",
    }).parentElement?.nextElementSibling;
    expect(available?.textContent).toMatch(/google drive/i);
    expect(available?.textContent).toMatch(/github/i);
    expect(available?.textContent).toMatch(/jira/i);
    // Jira Connect opens the Hub wizard (button), not a direct OAuth link.
    expect(
      connectLinks.find((link) =>
        link
          .getAttribute("href")
          ?.includes("/api/v1/connectors/jira/oauth/start"),
      ),
    ).toBeUndefined();
    const jiraHeading = await screen.findByRole("heading", { name: "Jira" });
    const jiraCard = jiraHeading.closest("article");
    expect(jiraCard).not.toBeNull();
    await waitFor(() => {
      expect(
        within(jiraCard as HTMLElement).getByRole("button", {
          name: /^connect$/i,
        }),
      ).toBeInTheDocument();
    });
    expect(available?.textContent).not.toMatch(/issues and stories/i);
    expect(
      screen.queryByRole("button", { name: /Sync/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Knowledge Hub" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /sources/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /documents/i })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /add files/i }),
    ).toBeInTheDocument();
  });

  it("moves Google Drive to Connected sources after authorization", async () => {
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([]))}
        loadSettings={loadSettings}
        getDriveStatus={async () => ({
          configured: false,
          available: true,
          connected: true,
          oauth_ready: true,
          account_email: "ada@example.com",
          document_count: 2,
          folder_count: 1,
          last_sync: null,
          reauthorization_required: false,
          setup_required: false,
          connection_state: "ready",
          sync_scope: "1 folder",
        })}
      />,
    );

    await waitFor(() => {
      const connected = screen.getByRole("heading", {
        name: "Connected sources",
      }).parentElement?.nextElementSibling;
      expect(connected?.textContent).toMatch(/google drive/i);
    });
    expect(
      await screen.findByRole("button", { name: /Sync/i }),
    ).toBeInTheDocument();
    const available = screen.getByRole("heading", {
      name: "Available connectors",
    }).parentElement?.nextElementSibling;
    expect(available?.textContent).not.toMatch(/google drive/i);
  });

  it("opens the Drive picker after OAuth when the panel remounts as connected", async () => {
    window.history.pushState({}, "", "/documents?drive=connected");
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([]))}
        loadSettings={loadSettings}
        getDriveStatus={async () => ({
          configured: false,
          available: true,
          connected: true,
          oauth_ready: true,
          account_email: "ada@example.com",
          document_count: 0,
          folder_count: 0,
          last_sync: null,
          reauthorization_required: false,
          setup_required: true,
          connection_state: "setup_required",
          sync_scope: null,
        })}
      />,
    );

    await waitFor(() => {
      expect(
        screen.getByRole("dialog", {
          name: /choose from google drive/i,
        }),
      ).toBeInTheDocument();
    });
  });

  it("fetches chunks only for a ready selection with source_id and source_type", async () => {
    const listChunks = vi.fn().mockResolvedValue({
      chunks: [
        {
          index: 0,
          content: "first body",
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "Spec",
          provider: "upload",
          content_format: "markdown",
          extra: {},
        },
      ],
      has_more: false,
    });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({ status: "failed", has_error: true, error_summary: "boom" }),
            doc({
              source_id: "src-ready",
              file_name: "ready.md",
              status: "ready",
              chunk_count: 1,
            }),
          ]),
        )}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    expect(listChunks).not.toHaveBeenCalled();

    const dialog = await openChunkSheet(user, /^ready\.md$/i);

    await waitFor(() => {
      expect(listChunks).toHaveBeenCalledWith(
        expect.objectContaining({
          sourceId: "src-ready",
          sourceType: "knowledge_document",
        }),
      );
    });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(await screen.findByText("first body")).toBeInTheDocument();
    expect(screen.getByText("01")).toBeInTheDocument();
    expect(screen.getByText(/showing 1 chunk$/i)).toBeInTheDocument();
  });

  it("does not open the chunk sheet for failed or zero-chunk documents", async () => {
    const listChunks = vi.fn().mockResolvedValue({ chunks: [], has_more: false });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({
              source_id: "src-failed",
              file_name: "failed.md",
              status: "failed",
              chunk_count: 0,
              has_error: true,
              error_summary: "boom",
            }),
            doc({
              source_id: "src-empty",
              file_name: "empty.md",
              status: "ready",
              chunk_count: 0,
            }),
          ]),
        )}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openDocumentsTab(user);
    await user.click(
      screen.getByRole("button", { name: /^failed\.md$/i }),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: /^empty\.md$/i }),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(listChunks).not.toHaveBeenCalled();
  });

  it("does not open the chunk sheet when the delete control is used", async () => {
    const listChunks = vi.fn().mockResolvedValue({
      chunks: [
        {
          index: 0,
          content: "should not load",
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "Spec",
          provider: "upload",
          content_format: "markdown",
          extra: {},
        },
      ],
      has_more: false,
    });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openDocumentsTab(user);
    await user.click(
      screen.getByRole("button", { name: /delete spec\.md/i }),
    );
    expect(
      await screen.findByRole("dialog", { name: /delete document/i }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: /spec\.md/i })).toBeNull();
    expect(listChunks).not.toHaveBeenCalled();
  });

  it("closes the chunk sheet on Escape and restores focus to the row", async () => {
    const listChunks = vi.fn().mockResolvedValue({
      chunks: [
        {
          index: 0,
          content: "focus body",
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "Spec",
          provider: "upload",
          content_format: "markdown",
          extra: {},
        },
      ],
      has_more: false,
    });
    const getContent = vi.fn().mockResolvedValue({
      blob: new Blob(["# Spec"], { type: "text/markdown" }),
      fileName: "spec.md",
      contentType: "text/markdown",
    });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        listChunks={listChunks}
        getContent={getContent}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    const row = await openChunkSheet(user, /^spec\.md$/i);
    expect(row).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: /^spec\.md$/i }),
      );
    });
  });

  it("filters chunks locally and updates the live result count", async () => {
    const listChunks = vi.fn().mockResolvedValue({
      chunks: [
        {
          index: 0,
          content: "alpha policy text",
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "Spec",
          provider: "upload",
          content_format: "markdown",
          extra: { page: "1" },
        },
        {
          index: 1,
          content: "beta recovery codes",
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "Spec",
          provider: "upload",
          content_format: "markdown",
          extra: {},
        },
      ],
      has_more: false,
    });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc({ chunk_count: 2 })]))}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    expect(await screen.findByText(/showing 2 chunks/i)).toBeInTheDocument();
    expect(screen.getByText(/page 1/i)).toBeInTheDocument();

    await user.type(
      screen.getByRole("searchbox", { name: /search chunks/i }),
      "recovery",
    );
    expect(await screen.findByText(/showing 1 chunk$/i)).toBeInTheDocument();
    expect(screen.getByText(/beta recovery codes/i)).toBeInTheDocument();
    expect(screen.queryByText(/alpha policy text/i)).not.toBeInTheDocument();

    await user.clear(
      screen.getByRole("searchbox", { name: /search chunks/i }),
    );
    await user.type(
      screen.getByRole("searchbox", { name: /search chunks/i }),
      "zzzz",
    );
    expect(await screen.findByText(/no matching chunks/i)).toBeInTheDocument();
  });

  it("expands accordion items to reveal full content and chunk id", async () => {
    const listChunks = vi.fn().mockResolvedValue({
      chunks: [
        {
          index: 3,
          content: "full accordion body",
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "Spec",
          provider: "upload",
          content_format: "markdown",
          extra: {},
        },
      ],
      has_more: false,
    });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc({ chunk_count: 1 })]))}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    expect(await screen.findByText("04")).toBeInTheDocument();
    expect(screen.queryByText(/chunk id · 3/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /04/i }));
    expect(await screen.findByText(/chunk id · 3/i)).toBeInTheDocument();
    const sheet = screen.getByRole("dialog");
    expect(
      within(sheet).getByRole("button", { name: /^copy$/i }),
    ).toBeInTheDocument();
  });

  it("shows empty chunk state for a ready document with no stored chunks", async () => {
    const empty = vi.fn().mockResolvedValue({ chunks: [], has_more: false });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        listChunks={empty}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    expect(
      await screen.findByText(/no stored chunks for this document/i),
    ).toBeInTheDocument();
  });

  it("shows not-found chunk state and refreshes the catalog on 404", async () => {
    let resolveRefresh: ((value: DocumentListResponse) => void) | undefined;
    const list = vi
      .fn()
      .mockResolvedValueOnce(listResponse([doc()]))
      .mockImplementationOnce(
        () =>
          new Promise<DocumentListResponse>((resolve) => {
            resolveRefresh = resolve;
          }),
      );
    const notFound = vi
      .fn()
      .mockRejectedValue(
        new ApiError({
          status: 404,
          title: "Document not found",
          detail: "The requested document was not found.",
          code: "document_not_found",
        }),
      );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        listChunks={notFound}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    expect(
      await screen.findByText(/document was not found in the catalog/i),
    ).toBeInTheDocument();
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
    resolveRefresh?.(listResponse([]));
    await waitFor(() => {
      expect(screen.queryByText("spec.md")).not.toBeInTheDocument();
    });
  });

  it("shows error chunk state when the chunks request fails", async () => {
    const failing = vi
      .fn()
      .mockRejectedValue(
        new ApiError({
          status: 500,
          title: "Operational error",
          detail: "chunks boom",
          code: "operational_error",
        }),
      );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        listChunks={failing}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    expect(await screen.findByText("chunks boom")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /^retry$/i }),
    ).toBeInTheDocument();
  });

  it("aborts in-flight chunk fetch when the sheet closes and another opens", async () => {
    let resolveFirst:
      | ((value: { chunks: []; has_more: boolean }) => void)
      | undefined;
    const firstSignal = { current: null as AbortSignal | null };
    const listChunks = vi.fn().mockImplementation((options: { signal?: AbortSignal; sourceId: string }) => {
      if (options.sourceId === "src-1") {
        firstSignal.current = options.signal ?? null;
        return new Promise<{ chunks: []; has_more: boolean }>((resolve) => {
          resolveFirst = resolve;
        });
      }
      return Promise.resolve({
        chunks: [
          {
            index: 0,
            content: "second doc chunk",
            source_id: "src-2",
            source_type: "knowledge_document",
            title: null,
            provider: null,
            content_format: null,
            extra: {},
          },
        ],
        has_more: false,
      });
    });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc(),
            doc({ source_id: "src-2", file_name: "other.md", chunk_count: 1 }),
          ]),
        )}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    await waitFor(() => expect(listChunks).toHaveBeenCalled());
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(firstSignal.current?.aborted).toBe(true);
    });
    await user.click(screen.getByRole("button", { name: /^other\.md$/i }));
    expect(await screen.findByText("second doc chunk")).toBeInTheDocument();
    resolveFirst?.({ chunks: [], has_more: false });
    expect(screen.queryByText("first body")).not.toBeInTheDocument();
  });

  it("refetches chunks after confirmed version update when the sheet is reopened", async () => {
    const listChunks = vi.fn().mockResolvedValue({ chunks: [], has_more: false });
    const list = vi
      .fn()
      .mockResolvedValueOnce(
        listResponse([
          doc({
            chunk_count: 1,
            created_at: "2026-09-05T09:12:44+00:00",
            updated_at: "2026-09-05T09:12:44+00:00",
          }),
        ]),
      )
      .mockResolvedValueOnce(
        listResponse([
          doc({
            chunk_count: 1,
            created_at: "2026-09-05T09:12:44+00:00",
            updated_at: "2026-09-10T12:00:00+00:00",
          }),
        ]),
      );
    const upload = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "Possible document version",
        detail: "A document with the same file name already exists.",
        code: "version_candidates",
        candidates: [
          {
            source_id: "src-1",
            source_type: "knowledge_document",
            file_name: "spec.md",
            updated_at: "2026-09-05T09:12:44+00:00",
          },
        ],
      }),
    );
    const updateVersion = vi.fn().mockResolvedValue(
      doc({
        chunk_count: 1,
        created_at: "2026-09-05T09:12:44+00:00",
        updated_at: "2026-09-10T12:00:00+00:00",
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        listChunks={listChunks}
        upload={upload}
        updateVersion={updateVersion}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    await waitFor(() => expect(listChunks).toHaveBeenCalledTimes(1));
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    await user.click(screen.getByRole("tab", { name: /sources/i }));
    await openUploadModal(user);
    const file = new File(["# v2"], "spec.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));
    const dialog = await screen.findByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", {
        name: /replace existing spec\.md updated/i,
      }),
    );

    await waitFor(() => expect(updateVersion).toHaveBeenCalled());
    await user.click(screen.getByRole("button", { name: /^spec\.md$/i }));
    await waitFor(() => expect(listChunks).toHaveBeenCalledTimes(2));
    expect(listChunks.mock.calls[1][0]).toEqual(
      expect.objectContaining({
        sourceId: "src-1",
        sourceType: "knowledge_document",
      }),
    );
  });

  it("loads more chunks and hides the phantom button at exact page size", async () => {
    const page1 = Array.from({ length: 50 }, (_, index) => ({
      index,
      content: `body-${index}`,
      source_id: "src-1",
      source_type: "knowledge_document",
      title: "Spec",
      provider: "upload",
      content_format: "markdown",
      extra: {},
    }));
    const page2 = Array.from({ length: 10 }, (_, index) => ({
      index: index + 50,
      content: `body-${index + 50}`,
      source_id: "src-1",
      source_type: "knowledge_document",
      title: "Spec",
      provider: "upload",
      content_format: "markdown",
      extra: {},
    }));
    const listChunks = vi
      .fn()
      .mockResolvedValueOnce({ chunks: page1, has_more: true })
      .mockResolvedValueOnce({ chunks: page2, has_more: false });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc({ chunk_count: 60 })]))}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    expect(await screen.findByText("body-0")).toBeInTheDocument();
    expect(screen.getByText(/showing 50 chunks \(more available\)/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /load more chunks/i }));

    await waitFor(() => expect(listChunks).toHaveBeenCalledTimes(2));
    expect(listChunks.mock.calls[1][0]).toEqual(
      expect.objectContaining({ offset: 50, limit: 50 }),
    );
    expect(await screen.findByText("body-59")).toBeInTheDocument();
    expect(screen.getByText(/^showing 60 chunks$/i)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /load more chunks/i }),
    ).not.toBeInTheDocument();
  });

  it("does not show load more when chunk_count equals the first page size", async () => {
    const page = Array.from({ length: 50 }, (_, index) => ({
      index,
      content: `exact-${index}`,
      source_id: "src-1",
      source_type: "knowledge_document",
      title: "Spec",
      provider: "upload",
      content_format: "markdown",
      extra: {},
    }));
    const listChunks = vi.fn().mockResolvedValue({ chunks: page, has_more: false });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc({ chunk_count: 50 })]))}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    expect(await screen.findByText("exact-0")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /load more chunks/i }),
    ).not.toBeInTheDocument();
    expect(listChunks).toHaveBeenCalledTimes(1);
  });

  it("ignores a stale load-more response after the sheet switches documents", async () => {
    let resolveMore: ((value: { chunks: unknown[]; has_more: boolean }) => void) | undefined;
    const listChunks = vi.fn().mockImplementation(
      (options: { sourceId: string; offset?: number }) => {
        if (options.sourceId === "src-1" && (options.offset ?? 0) === 0) {
          return Promise.resolve({
            chunks: Array.from({ length: 50 }, (_, index) => ({
              index,
              content: `a-${index}`,
              source_id: "src-1",
              source_type: "knowledge_document",
              title: "A",
              provider: "upload",
              content_format: "markdown",
              extra: {},
            })),
            has_more: true,
          });
        }
        if (options.sourceId === "src-1" && options.offset === 50) {
          return new Promise<{ chunks: unknown[]; has_more: boolean }>((resolve) => {
            resolveMore = resolve;
          });
        }
        return Promise.resolve({
          chunks: [
            {
              index: 0,
              content: "b-only",
              source_id: "src-2",
              source_type: "knowledge_document",
              title: "B",
              provider: "upload",
              content_format: "markdown",
              extra: {},
            },
          ],
          has_more: false,
        });
      },
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({ source_id: "src-1", file_name: "a.md", chunk_count: 60 }),
            doc({ source_id: "src-2", file_name: "b.md", chunk_count: 1 }),
          ]),
        )}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^a\.md$/i);
    expect(await screen.findByText("a-0")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /load more chunks/i }));
    await waitFor(() => expect(resolveMore).toBeDefined());

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: /^b\.md$/i }));
    expect(await screen.findByText("b-only")).toBeInTheDocument();

    resolveMore?.({
      chunks: [
        {
          index: 50,
          content: "stale-a",
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "A",
          provider: "upload",
          content_format: "markdown",
          extra: {},
        },
      ],
      has_more: false,
    });
    await waitFor(() => expect(screen.getByText("b-only")).toBeInTheDocument());
    expect(screen.queryByText("stale-a")).not.toBeInTheDocument();
  });

  it("keeps loaded chunks when load more fails", async () => {
    const listChunks = vi
      .fn()
      .mockResolvedValueOnce({
        chunks: Array.from({ length: 50 }, (_, index) => ({
          index,
          content: `keep-${index}`,
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "Spec",
          provider: "upload",
          content_format: "markdown",
          extra: {},
        })),
        has_more: true,
      })
      .mockRejectedValueOnce(ApiError.aborted());
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc({ chunk_count: 60 })]))}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    expect(await screen.findByText("keep-0")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /load more chunks/i }));
    expect(
      await screen.findByText(/cancelled or timed out/i),
    ).toBeInTheDocument();
    expect(screen.getByText("keep-0")).toBeInTheDocument();
    expect(screen.getByText(/showing 50 chunks \(more available\)/i)).toBeInTheDocument();
  });

  it("refetches chunks when only chunk_count changes after reopen", async () => {
    const listChunks = vi.fn().mockResolvedValue({ chunks: [], has_more: false });
    const list = vi
      .fn()
      .mockResolvedValueOnce(
        listResponse([
          doc({
            chunk_count: 1,
            created_at: "2026-09-05T09:12:44+00:00",
            updated_at: "2026-09-05T09:12:44+00:00",
          }),
        ]),
      )
      .mockResolvedValueOnce(
        listResponse([
          doc({
            chunk_count: 2,
            created_at: "2026-09-05T09:12:44+00:00",
            updated_at: "2026-09-05T09:12:44+00:00",
          }),
        ]),
      );
    const upload = vi.fn().mockRejectedValue(
      new ApiError({
        status: 409,
        title: "Possible document version",
        detail: "A document with the same file name already exists.",
        code: "version_candidates",
        candidates: [
          {
            source_id: "src-1",
            source_type: "knowledge_document",
            file_name: "spec.md",
            updated_at: "2026-09-05T09:12:44+00:00",
          },
        ],
      }),
    );
    const updateVersion = vi.fn().mockResolvedValue(
      doc({
        chunk_count: 2,
        created_at: "2026-09-05T09:12:44+00:00",
        updated_at: "2026-09-05T09:12:44+00:00",
      }),
    );
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        listChunks={listChunks}
        upload={upload}
        updateVersion={updateVersion}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openChunkSheet(user, /^spec\.md$/i);
    await waitFor(() => expect(listChunks).toHaveBeenCalledTimes(1));
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    await user.click(screen.getByRole("tab", { name: /sources/i }));
    await openUploadModal(user);
    const file = new File(["# v2"], "spec.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/document file/i), file);
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));
    const dialog = await screen.findByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", {
        name: /replace existing spec\.md updated/i,
      }),
    );

    await waitFor(() => expect(updateVersion).toHaveBeenCalled());
    await user.click(screen.getByRole("button", { name: /^spec\.md$/i }));
    await waitFor(() => expect(listChunks).toHaveBeenCalledTimes(2));
  });

  it("does not fetch chunks until an eligible row opens the sheet", async () => {
    const listChunks = vi.fn().mockResolvedValue({
      chunks: [
        {
          index: 0,
          content: "hidden-body",
          source_id: "src-1",
          source_type: "knowledge_document",
          title: "Spec",
          provider: "upload",
          content_format: "markdown",
          extra: {},
        },
      ],
      has_more: false,
    });
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({ source_id: "src-1", file_name: "upload.md" }),
            doc({
              source_id: "drive-1",
              file_name: "drive.md",
              source_type: "google_drive",
            }),
          ]),
        )}
        listChunks={listChunks}
        loadSettings={loadSettings}
      />,
    );
    const user = userEvent.setup();
    await openDocumentsTab(user);
    expect(listChunks).not.toHaveBeenCalled();

    await user.click(screen.getByRole("combobox", { name: /^source$/i }));
    await user.click(screen.getByRole("option", { name: /google drive/i }));
    await waitFor(() => {
      expect(screen.queryByText("upload.md")).not.toBeInTheDocument();
    });
    expect(listChunks).not.toHaveBeenCalled();
    expect(screen.queryByText("hidden-body")).not.toBeInTheDocument();
  });

  it("does not fetch content on mount or after upload or delete without row activation", async () => {
    const user = userEvent.setup();
    const getContent = vi.fn();
    const list = vi
      .fn()
      .mockResolvedValueOnce(listResponse([doc()]))
      .mockResolvedValueOnce(listResponse([doc({ source_id: "new-id" })]))
      .mockResolvedValueOnce(listResponse([]));
    const upload = vi.fn().mockResolvedValue(doc({ source_id: "new-id" }));
    const remove = vi.fn().mockResolvedValue(undefined);

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={list}
        upload={upload}
        remove={remove}
        getContent={getContent}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    expect(getContent).not.toHaveBeenCalled();

    await user.click(screen.getByRole("tab", { name: /sources/i }));
    await openUploadModal(user);
    await user.upload(
      screen.getByLabelText(/document file/i),
      new File(["# hello"], "spec.md", { type: "text/markdown" }),
    );
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));
    expect(await screen.findByText(/uploaded spec\.md/i)).toBeInTheDocument();
    expect(getContent).not.toHaveBeenCalled();

    await openDocumentsTab(user);
    await user.click(screen.getByRole("button", { name: /delete spec\.md/i }));
    const dialog = await screen.findByRole("dialog", {
      name: /delete document/i,
    });
    await user.click(within(dialog).getByRole("button", { name: /^delete$/i }));
    expect(await screen.findByText(/deleted “spec\.md”/i)).toBeInTheDocument();
    expect(getContent).not.toHaveBeenCalled();
  });

  it("hides preview controls when the original file is unavailable", async () => {
    const user = userEvent.setup();
    const getContent = vi.fn();
    const download = vi.fn();

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({
              has_stored_content: false,
              has_error: true,
              error_summary: "Original file unavailable for preview.",
            }),
          ]),
        )}
        getContent={getContent}
        download={download}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    await user.click(
      screen.getByRole("button", { name: /^spec\.md$/i }),
    );

    expect(
      screen.queryByRole("button", { name: /^download spec\.md$/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: /preview spec\.md/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/original file is unavailable for preview or download/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
    expect(getContent).not.toHaveBeenCalled();
    expect(download).not.toHaveBeenCalled();
  });

  it("shows pending status without a lower details card", async () => {
    const user = userEvent.setup();

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({
              status: "pending",
              has_stored_content: false,
              chunk_count: 0,
            }),
          ]),
        )}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");

    expect(screen.getByText("pending")).toBeInTheDocument();
    expect(screen.queryByText(/still pending/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: /preview spec\.md/i }),
    ).not.toBeInTheDocument();
  });

  it("loads a preview from the filename and downloads through the injected helper", async () => {
    const user = userEvent.setup();
    const anchorClick = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    const getContent = vi.fn().mockResolvedValue({
      blob: new Blob(["# preview"]),
      contentType: "text/html",
      fileName: "ignored.html",
    });
    const download = vi.fn().mockResolvedValue({
      blob: new Blob(["download"]),
      contentType: "application/octet-stream",
      fileName: null,
    });

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        getContent={getContent}
        download={download}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("spec.md");
    expect(getContent).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: /^preview spec\.md$/i }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^spec\.md$/i }));

    expect(await screen.findByText("# preview")).toBeInTheDocument();
    expect(getContent).toHaveBeenCalledWith(
      expect.objectContaining({
        baseUrl: "http://api.test",
        sourceId: "src-1",
        signal: expect.any(AbortSignal),
      }),
    );

    await user.click(
      screen.getByRole("button", { name: /^download spec\.md$/i }),
    );

    await waitFor(() => {
      expect(download).toHaveBeenCalledWith(
        expect.objectContaining({
          baseUrl: "http://api.test",
          sourceId: "src-1",
        }),
      );
    });
    anchorClick.mockRestore();
  });

  it("keeps abort timeouts distinct from backend-unavailable messaging", async () => {
    const user = userEvent.setup();
    const upload = vi.fn().mockRejectedValue(ApiError.aborted());

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([]))}
        upload={upload}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await user.click(screen.getByRole("tab", { name: /sources/i }));
    await openUploadModal(user);
    await user.upload(
      screen.getByLabelText(/document file/i),
      new File(["# hello"], "spec.md", { type: "text/markdown" }),
    );
    await user.click(screen.getByRole("button", { name: /^Upload$/i }));

    expect(
      await screen.findByText(/cancelled or timed out/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/backend unavailable/i)).not.toBeInTheDocument();
  });

  it("exposes a single Download control while preview is open", async () => {
    const user = userEvent.setup();
    const getContent = vi.fn().mockResolvedValue({
      blob: new Blob(["# preview"]),
      contentType: "text/plain",
      fileName: null,
    });

    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(listResponse([doc()]))}
        getContent={getContent}
        download={vi.fn().mockResolvedValue({
          blob: new Blob(["download"]),
          contentType: "application/octet-stream",
          fileName: null,
        })}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await user.click(screen.getByRole("button", { name: /^spec\.md$/i }));
    expect(await screen.findByText("# preview")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^preview spec\.md$/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.getAllByRole("button", { name: /^download spec\.md$/i }),
    ).toHaveLength(1);
  });

  it("keeps the documents results container stable for empty and filtered states", async () => {
    const user = userEvent.setup();
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({ source_id: "src-1", file_name: "alpha.md" }),
            doc({
              source_id: "drive-1",
              source_type: "google_drive",
              file_name: "drive-note.md",
            }),
          ]),
        )}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    const results = await screen.findByTestId("documents-results");
    expect(results).toBeInTheDocument();
    expect(within(results).getByText("alpha.md")).toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
    expect(screen.queryByText(/select a document to (see|view) details/i)).not.toBeInTheDocument();

    await user.type(screen.getByPlaceholderText(/search documents/i), "zzz");
    expect(
      within(results).getByText(/no matching documents/i),
    ).toBeInTheDocument();
    expect(screen.getByTestId("documents-results")).toBe(results);
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();

    await user.clear(screen.getByPlaceholderText(/search documents/i));
    expect(within(results).getByText("alpha.md")).toBeInTheDocument();

    await user.click(screen.getByRole("combobox", { name: /^source$/i }));
    await user.click(screen.getByRole("option", { name: /google drive/i }));
    expect(within(results).getByText("drive-note.md")).toBeInTheDocument();
    expect(within(results).queryByText("alpha.md")).not.toBeInTheDocument();
    expect(screen.getByTestId("documents-results")).toBe(results);
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();
  });

  it("preserves selection while searching and clears it when filtered out", async () => {
    const user = userEvent.setup();
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({ source_id: "src-1", file_name: "alpha.md" }),
            doc({ source_id: "src-2", file_name: "beta.md" }),
          ]),
        )}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    const results = await screen.findByTestId("documents-results");
    await user.click(screen.getByRole("button", { name: /^alpha\.md$/i }));
    expect(screen.getByRole("button", { name: /^alpha\.md$/i })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByText("src-1")).not.toBeInTheDocument();
    expect(screen.queryByTestId("documents-detail")).not.toBeInTheDocument();

    await user.type(screen.getByPlaceholderText(/search documents/i), "alp");
    expect(screen.getByRole("button", { name: /^alpha\.md$/i })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByTestId("documents-results")).toBe(results);

    await user.clear(screen.getByPlaceholderText(/search documents/i));
    await user.type(screen.getByPlaceholderText(/search documents/i), "zzz");
    expect(
      within(results).getByText(/no matching documents/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^alpha\.md$/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/select a document to (see|view) details/i)).not.toBeInTheDocument();
    expect(screen.getByTestId("documents-results")).toBe(results);
  });

  it("does not show upload preview controls for Google Drive rows", async () => {
    const user = userEvent.setup();
    render(
      <DocumentsPanel
        apiBaseUrl="http://api.test"
        list={vi.fn().mockResolvedValue(
          listResponse([
            doc({
              source_id: "drive-1",
              source_type: "google_drive",
              file_name: "drive-note.md",
            }),
          ]),
        )}
        loadSettings={loadSettings}
      />,
    );

    await openDocumentsTab(user);
    await screen.findByText("drive-note.md");
    expect(
      screen.queryByText(/managed by google drive sync/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/managed by github sync/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^preview drive-note\.md$/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/catalog identity is the source id/i),
    ).not.toBeInTheDocument();
  });
});
