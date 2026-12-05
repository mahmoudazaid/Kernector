"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  startTransition,
  type ChangeEvent,
  type FormEvent,
} from "react";
import { DocumentViewer } from "@/components/documents/DocumentViewer";
import {
  DocumentChunksSheet,
} from "@/components/documents/DocumentChunksSheet";
import {
  GoogleDrivePanel,
  type GoogleDrivePanelProps,
} from "@/components/documents/GoogleDrivePanel";
import {
  GitHubPanel,
  type GitHubPanelProps,
} from "@/components/documents/GitHubPanel";
import {
  JiraIcon,
  JiraPanel,
  type JiraPanelProps,
} from "@/components/documents/JiraPanel";
import {
  captureDriveCallback,
  peekDriveCallback,
} from "@/lib/documents/drive-callback";
import {
  captureGithubCallback,
  peekGithubCallback,
} from "@/lib/documents/github-callback";
import {
  captureJiraCallback,
  peekJiraCallback,
} from "@/lib/documents/jira-callback";
import { triggerBrowserDownload } from "@/lib/documents/download";
import { EmptyState } from "@/components/states/EmptyState";
import { LoadingState } from "@/components/states/LoadingState";
import { UnavailableState } from "@/components/states/UnavailableState";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { DialogFrame } from "@/components/ui/DialogFrame";
import { Loader } from "@/components/ui/Loader";
import { SoftSelect } from "@/components/ui/SoftSelect";
import {
  deleteDocument,
  downloadDocument,
  getDocumentContent,
  DOCUMENT_CHUNKS_MAX_EMPTY_WINDOWS,
  DOCUMENT_CHUNKS_PAGE_SIZE,
  listDocumentChunks,
  listDocuments,
  replaceDocument,
  uploadDocument,
  type CatalogDocumentResponse,
  type CreatedDocumentResponse,
  type DeleteDocumentOptions,
  type DocumentBlobOptions,
  type DocumentChunkListResponse,
  type DocumentChunkResponse,
  type DocumentListResponse,
  type HubSourceType,
  type ListDocumentChunksOptions,
  type ListDocumentsOptions,
  type ReplaceDocumentOptions,
  type UploadDocumentOptions,
} from "@/lib/api/documents";
import type { ApiBlobResult } from "@/lib/api/client";
import {
  ApiError,
  isBackendUnavailable,
  type DuplicateContentCandidate,
} from "@/lib/api/errors";
import { validateUpload } from "@/lib/documents/upload";
import { formatTimestamp } from "@/lib/format/timestamp";
import {
  useRuntimeCatalog,
  type RuntimeCatalogLoader,
} from "@/lib/settings/use-runtime-catalog";
import { useAuthOptional } from "@/lib/auth/use-auth";
import {
  hasWorkspacePermission,
  listWorkspaceEffectivePermissions,
} from "@/lib/api/workspace-rbac";

export type DocumentsPanelProps = {
  apiBaseUrl: string;
  list?: (options: ListDocumentsOptions) => Promise<DocumentListResponse>;
  listChunks?: (
    options: ListDocumentChunksOptions,
  ) => Promise<DocumentChunkListResponse>;
  upload?: (options: UploadDocumentOptions) => Promise<CreatedDocumentResponse>;
  replace?: (
    options: ReplaceDocumentOptions,
  ) => Promise<CatalogDocumentResponse>;
  remove?: (options: DeleteDocumentOptions) => Promise<void>;
  getContent?: (options: DocumentBlobOptions) => Promise<ApiBlobResult>;
  download?: (options: DocumentBlobOptions) => Promise<ApiBlobResult>;
  loadSettings?: RuntimeCatalogLoader;
  getDriveStatus?: GoogleDrivePanelProps["getStatus"];
  syncDrive?: GoogleDrivePanelProps["syncNow"];
  disconnectDrive?: GoogleDrivePanelProps["disconnect"];
  getGitHubStatus?: GitHubPanelProps["getStatus"];
  syncGitHub?: GitHubPanelProps["syncNow"];
  disconnectGitHub?: GitHubPanelProps["disconnect"];
  getJiraStatus?: JiraPanelProps["getStatus"];
  syncJira?: JiraPanelProps["syncNow"];
  disconnectJira?: JiraPanelProps["disconnect"];
  /** Workspace ``workspace.connectors.manage``; forwarded to JiraPanel. */
  canManageConnectors?: JiraPanelProps["canManageConnectors"];
  getJiraConfiguration?: JiraPanelProps["getConfiguration"];
  putJiraConfiguration?: JiraPanelProps["putConfiguration"];
};

const GOOGLE_DRIVE_SOURCE = "google_drive";
const GITHUB_SOURCE = "github";
const JIRA_SOURCE = "jira";

type CatalogView =
  | { kind: "loading" }
  | { kind: "unavailable" }
  | {
      kind: "error";
      message: string;
      documents: CatalogDocumentResponse[];
    }
  | {
      kind: "ready";
      documents: CatalogDocumentResponse[];
    };

type ChunksView =
  | { kind: "idle" }
  | { kind: "loading" }
  | {
      kind: "ready";
      chunks: DocumentChunkResponse[];
      hasMore: boolean;
      /** Next positional offset for the server (not merged chunk count). */
      nextOffset: number;
      loadMoreError: string | null;
    }
  | { kind: "empty" }
  | { kind: "not_found" }
  | { kind: "error"; message: string };

type ActionFeedback =
  | { kind: "idle" }
  | { kind: "success"; message: string }
  | { kind: "error"; message: string };

const EMPTY_COPY =
  "No uploaded documents yet. Seed-corpus documents are managed separately and do not appear here.";

const HUB_LEDE =
  "Connect knowledge sources, control synchronization, and browse every indexed document in one place.";

const PLANNED_CONNECTORS = [
  { name: "Confluence", kind: "Team documentation" },
] as const;

const SOURCE_FILTERS = [
  "All sources",
  "File uploads",
  "Google Drive",
  "GitHub",
  "Jira",
] as const;

function isHubSourceType(value: string): value is HubSourceType {
  return (
    value === "knowledge_document" ||
    value === "google_drive" ||
    value === "github" ||
    value === "jira"
  );
}

function maxEmptyWindowsForSelection(chunkCount: number | null | undefined): number {
  if (typeof chunkCount === "number" && chunkCount > 0) {
    return Math.max(
      DOCUMENT_CHUNKS_MAX_EMPTY_WINDOWS,
      Math.ceil(chunkCount / DOCUMENT_CHUNKS_PAGE_SIZE),
    );
  }
  return DOCUMENT_CHUNKS_MAX_EMPTY_WINDOWS;
}

async function fetchNextNonEmptyPage(options: {
  listChunks: (
    options: ListDocumentChunksOptions,
  ) => Promise<DocumentChunkListResponse>;
  baseUrl: string;
  sourceId: string;
  sourceType: HubSourceType;
  offset: number;
  signal: AbortSignal;
  maxEmptyWindows: number;
}): Promise<{
  chunks: DocumentChunkResponse[];
  hasMore: boolean;
  nextOffset: number;
} | null> {
  const listChunks = options.listChunks;
  let offset = options.offset;
  let emptyWindows = 0;
  for (;;) {
    const response = await listChunks({
      baseUrl: options.baseUrl,
      sourceId: options.sourceId,
      sourceType: options.sourceType,
      limit: DOCUMENT_CHUNKS_PAGE_SIZE,
      offset,
      signal: options.signal,
    });
    if (options.signal.aborted) {
      return null;
    }
    const nextOffset = offset + DOCUMENT_CHUNKS_PAGE_SIZE;
    if (response.chunks.length > 0) {
      return {
        chunks: response.chunks,
        hasMore: response.has_more,
        nextOffset,
      };
    }
    if (!response.has_more) {
      return { chunks: [], hasMore: false, nextOffset };
    }
    emptyWindows += 1;
    if (emptyWindows >= options.maxEmptyWindows) {
      return { chunks: [], hasMore: false, nextOffset };
    }
    offset = nextOffset;
  }
}

function isDriveDocument(doc: CatalogDocumentResponse): boolean {
  return doc.source_type === GOOGLE_DRIVE_SOURCE;
}

function isGitHubDocument(doc: CatalogDocumentResponse): boolean {
  return doc.source_type === GITHUB_SOURCE;
}

function isJiraDocument(doc: CatalogDocumentResponse): boolean {
  return doc.source_type === JIRA_SOURCE;
}

function isUploadDocument(doc: CatalogDocumentResponse): boolean {
  return !isDriveDocument(doc) && !isGitHubDocument(doc) && !isJiraDocument(doc);
}

/** Ready documents with stored chunks may open the inspect sheet. */
function canInspectChunks(doc: CatalogDocumentResponse): boolean {
  return (
    doc.status === "ready" &&
    doc.chunk_count > 0 &&
    isHubSourceType(doc.source_type)
  );
}

function sourceLabel(sourceType: string): string {
  if (sourceType === GOOGLE_DRIVE_SOURCE) {
    return "Google Drive";
  }
  if (sourceType === GITHUB_SOURCE) {
    return "GitHub";
  }
  if (sourceType === JIRA_SOURCE) {
    return "Jira";
  }
  return "File upload";
}

/** Split GitHub ``owner/repo:path`` into repo + path for display. */
function githubRepoAndPath(
  sourceId: string,
): { repo: string; path: string } | null {
  const colon = sourceId.indexOf(":");
  if (colon <= 0 || colon >= sourceId.length - 1) {
    return null;
  }
  return {
    repo: sourceId.slice(0, colon),
    path: sourceId.slice(colon + 1),
  };
}

/** Secondary row line under the file name (avoid raw ``repo:path`` colon jam). */
function documentLocator(doc: CatalogDocumentResponse): string {
  if (isGitHubDocument(doc)) {
    const parts = githubRepoAndPath(doc.source_id);
    if (parts) {
      return `${parts.repo} · ${parts.path}`;
    }
  }
  return doc.source_id;
}

/** Confirm copy matches conversation delete: quoted name, no opaque id dump. */
function deleteDocumentDescription(doc: CatalogDocumentResponse): string {
  if (isGitHubDocument(doc)) {
    const parts = githubRepoAndPath(doc.source_id);
    if (parts) {
      return `Delete “${doc.file_name}” from ${parts.repo} (${parts.path})? This cannot be undone.`;
    }
  }
  return `Delete “${doc.file_name}”? This cannot be undone.`;
}

function documentStatusClass(status: string): string | undefined {
  if (status === "ready") {
    return "kern-doc-ready";
  }
  if (status === "failed") {
    return "kern-doc-failed";
  }
  if (status === "degraded") {
    return "kern-doc-degraded";
  }
  return undefined;
}

function UploadIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path
        d="M10 13.5V4.5M10 4.5 6.5 8M10 4.5 13.5 8M4 13.5v1.2c0 .7.6 1.3 1.3 1.3h9.4c.7 0 1.3-.6 1.3-1.3v-1.2"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function DriveIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path
        d="M5.5 14.5h8.2c1.6 0 2.8-1.3 2.8-2.8 0-1.4-1-2.5-2.3-2.7A4 4 0 0 0 6.2 8.2 2.8 2.8 0 0 0 5.5 14.5Z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function GitHubMiniIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path
        d="M10 2.8a7.2 7.2 0 0 0-2.28 14.03c.36.07.5-.16.5-.35v-1.23c-2.03.44-2.46-.87-2.46-.87-.33-.84-.8-1.07-.8-1.07-.66-.45.05-.44.05-.44.73.05 1.11.75 1.11.75.65 1.11 1.7.79 2.12.6.06-.47.25-.79.46-.97-1.62-.18-3.32-.81-3.32-3.6 0-.8.28-1.45.75-1.96-.08-.18-.33-.92.07-1.91 0 0 .61-.2 2 .75a6.9 6.9 0 0 1 3.64 0c1.39-.95 2-.75 2-.75.4 1 .15 1.73.07 1.91.47.51.75 1.16.75 1.96 0 2.8-1.7 3.42-3.33 3.6.26.22.5.67.5 1.35v2c0 .2.13.42.5.35A7.2 7.2 0 0 0 10 2.8Z"
        fill="currentColor"
      />
    </svg>
  );
}

function PlannedIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path
        d="M4.5 5.2c1.8-.8 3.6-.8 5.5 0s3.7.8 5.5 0v9.1c-1.8.8-3.6.8-5.5 0s-3.7-.8-5.5 0V5.2Z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M10 5.4v8.7"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

const BACKEND_UNAVAILABLE_MESSAGE =
  "Backend unavailable. Start the FastAPI server and try again.";

function actionErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.detail;
  }
  return "The request failed. Please try again later.";
}

function actionErrorText(error: unknown): string {
  return isBackendUnavailable(error)
    ? BACKEND_UNAVAILABLE_MESSAGE
    : actionErrorMessage(error);
}

export function DocumentsPanel({
  apiBaseUrl,
  list = listDocuments,
  listChunks = listDocumentChunks,
  upload = uploadDocument,
  replace = replaceDocument,
  remove = deleteDocument,
  getContent = getDocumentContent,
  download = downloadDocument,
  loadSettings,
  getDriveStatus,
  syncDrive,
  disconnectDrive,
  getGitHubStatus,
  syncGitHub: syncGitHubNow,
  disconnectGitHub: disconnectGitHubNow,
  getJiraStatus,
  syncJira: syncJiraNow,
  disconnectJira: disconnectJiraNow,
  canManageConnectors,
  getJiraConfiguration,
  putJiraConfiguration,
}: DocumentsPanelProps) {
  const auth = useAuthOptional();
  const [resolvedCanManageConnectors, setResolvedCanManageConnectors] =
    useState(false);
  const {
    catalog: runtimeCatalog,
    error: settingsError,
    loading: settingsLoading,
    reload: reloadSettings,
  } = useRuntimeCatalog(apiBaseUrl, loadSettings);

  useEffect(() => {
    if (canManageConnectors !== undefined) {
      return;
    }
    const userId = auth?.user?.user_id;
    if (!userId) {
      setResolvedCanManageConnectors(false);
      return;
    }
    let cancelled = false;
    void listWorkspaceEffectivePermissions(userId, { baseUrl: apiBaseUrl })
      .then((effective) => {
        if (cancelled) {
          return;
        }
        setResolvedCanManageConnectors(
          hasWorkspacePermission(effective, "workspace.connectors.manage"),
        );
      })
      .catch(() => {
        if (!cancelled) {
          setResolvedCanManageConnectors(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [apiBaseUrl, auth?.user?.user_id, canManageConnectors]);

  const manageConnectors =
    canManageConnectors !== undefined
      ? canManageConnectors
      : resolvedCanManageConnectors;
  const constraints = runtimeCatalog?.constraints ?? null;
  const [catalog, setCatalog] = useState<CatalogView>({ kind: "loading" });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [chunksSheetOpen, setChunksSheetOpen] = useState(false);
  const [chunksView, setChunksView] = useState<ChunksView>({ kind: "idle" });
  const [chunksRetryToken, setChunksRetryToken] = useState(0);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [replaceFile, setReplaceFile] = useState<File | null>(null);
  const [uploadInputKey, setUploadInputKey] = useState(0);
  const [replaceInputKey, setReplaceInputKey] = useState(0);
  const [uploadDuplicates, setUploadDuplicates] = useState<
    DuplicateContentCandidate[] | null
  >(null);
  const [pendingDelete, setPendingDelete] =
    useState<CatalogDocumentResponse | null>(null);
  const [hubTab, setHubTab] = useState<"sources" | "documents">("sources");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [query, setQuery] = useState("");
  const [sourceFilter, setSourceFilter] =
    useState<(typeof SOURCE_FILTERS)[number]>("All sources");
  const [driveConnected, setDriveConnected] = useState(false);
  const [driveReloadToken, setDriveReloadToken] = useState(0);
  const [oauthCallback, setOauthCallback] = useState<string | null>(
    peekDriveCallback,
  );
  const [githubConnected, setGithubConnected] = useState(false);
  const [githubReloadToken, setGithubReloadToken] = useState(0);
  const [githubOauthCallback, setGithubOauthCallback] = useState<string | null>(
    peekGithubCallback,
  );
  const [jiraConnected, setJiraConnected] = useState(false);
  const [jiraReloadToken, setJiraReloadToken] = useState(0);
  const [jiraOauthCallback, setJiraOauthCallback] = useState<string | null>(
    peekJiraCallback,
  );
  const [drivePickerOpen, setDrivePickerOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<ActionFeedback>({ kind: "idle" });
  const [feedbackSeq, setFeedbackSeq] = useState(0);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadErrorSeq, setUploadErrorSeq] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [previewSourceId, setPreviewSourceId] = useState<string | null>(null);
  const [previewRefreshToken, setPreviewRefreshToken] = useState(0);
  const [downloadPendingId, setDownloadPendingId] = useState<string | null>(
    null,
  );
  const refreshSeqRef = useRef(0);
  const refreshAbortRef = useRef<AbortController | null>(null);
  const listChunksRef = useRef(listChunks);
  const loadMoreAbortRef = useRef<AbortController | null>(null);
  const loadedChunksKeyRef = useRef<string | null>(null);
  const [chunksLoadingMore, setChunksLoadingMore] = useState(false);
  const uploadErrorRef = useRef<HTMLDivElement>(null);
  const feedbackRef = useRef<HTMLDivElement>(null);
  const deleteRestoreRef = useRef<HTMLElement | null>(null);
  const chunksSheetRestoreRef = useRef<HTMLElement | null>(null);
  const dialogOpen =
    pendingDelete !== null ||
    uploadOpen ||
    drivePickerOpen ||
    chunksSheetOpen;

  useEffect(() => {
    listChunksRef.current = listChunks;
  });

  useEffect(() => {
    captureDriveCallback();
    captureGithubCallback();
    captureJiraCallback();
  }, []);

  useEffect(() => {
    if (feedback.kind === "idle" || dialogOpen) {
      return;
    }
    feedbackRef.current?.focus();
  }, [feedbackSeq, dialogOpen, feedback.kind]);

  useEffect(() => {
    if (uploadOpen && uploadError) {
      uploadErrorRef.current?.focus();
    }
  }, [uploadOpen, uploadError, uploadErrorSeq]);

  const announce = useCallback(
    (next: Exclude<ActionFeedback, { kind: "idle" }>) => {
      setFeedback(next);
      setFeedbackSeq((seq) => seq + 1);
    },
    [],
  );

  const clearFeedback = useCallback(() => {
    setFeedback({ kind: "idle" });
  }, []);

  function announceUploadError(message: string) {
    setUploadError(message);
    setUploadErrorSeq((seq) => seq + 1);
  }

  const openUploadDialog = useCallback(() => {
    clearFeedback();
    setUploadError(null);
    setUploadOpen(true);
  }, [clearFeedback]);

  const setPickerOpen = useCallback(
    (next: boolean) => {
      if (next) {
        clearFeedback();
      }
      setDrivePickerOpen(next);
    },
    [clearFeedback],
  );

  function retryAll() {
    if (settingsError) {
      reloadSettings();
    }
    if (catalog.kind === "error" || catalog.kind === "unavailable") {
      void refresh();
    }
  }

  async function refresh() {
    refreshAbortRef.current?.abort();
    const controller = new AbortController();
    refreshAbortRef.current = controller;
    const seq = ++refreshSeqRef.current;
    setRefreshing(true);
    try {
      const response = await list({
        baseUrl: apiBaseUrl,
        signal: controller.signal,
      });
      if (seq !== refreshSeqRef.current || controller.signal.aborted) {
        return;
      }
      startTransition(() => {
        setCatalog({
          kind: "ready",
          documents: response.documents,
        });
        setSelectedId((current) => {
          if (
            current &&
            response.documents.some((doc) => doc.source_id === current)
          ) {
            return current;
          }
          return response.documents[0]?.source_id ?? null;
        });
      });
    } catch (error) {
      if (seq !== refreshSeqRef.current || controller.signal.aborted) {
        return;
      }
      if (isBackendUnavailable(error)) {
        startTransition(() => setCatalog({ kind: "unavailable" }));
        return;
      }
      startTransition(() =>
        setCatalog((prev) => ({
          kind: "error",
          message: actionErrorMessage(error),
          documents:
            prev.kind === "ready" || prev.kind === "error"
              ? prev.documents
              : [],
        })),
      );
    } finally {
      if (seq === refreshSeqRef.current && !controller.signal.aborted) {
        setRefreshing(false);
      }
    }
  }

  // Initial load only — actions call refresh explicitly; the cleanup aborts an
  // in-flight list() so an unmount writes no state.
  useEffect(() => {
    void refresh();
    return () => {
      refreshAbortRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mount once
  }, []);

  const documents =
    catalog.kind === "ready" || catalog.kind === "error"
      ? catalog.documents
      : [];
  const uploadedDocuments = documents.filter((doc) => isUploadDocument(doc));
  const visibleDocuments = documents.filter((doc) => {
    if (sourceFilter === "Google Drive" && !isDriveDocument(doc)) {
      return false;
    }
    if (sourceFilter === "GitHub" && !isGitHubDocument(doc)) {
      return false;
    }
    if (sourceFilter === "Jira" && !isJiraDocument(doc)) {
      return false;
    }
    if (sourceFilter === "File uploads" && !isUploadDocument(doc)) {
      return false;
    }
    if (!query.trim()) {
      return true;
    }
    const needle = query.trim().toLowerCase();
    return (
      doc.file_name.toLowerCase().includes(needle) ||
      doc.source_id.toLowerCase().includes(needle)
    );
  });
  const selected =
    visibleDocuments.find((doc) => doc.source_id === selectedId) ?? null;
  const accept = constraints?.supported_upload_suffixes.join(",");
  const selectedSourceId = selected?.source_id ?? null;
  const selectedSourceType = selected?.source_type;
  const selectedStatus = selected?.status;
  const selectedChunkCount = selected?.chunk_count;
  const selectedUpdatedAt = selected?.updated_at;

  useEffect(() => {
    setReplaceFile(null);
    setReplaceInputKey((key) => key + 1);
  }, [selectedSourceId]);

  useEffect(() => {
    if (hubTab !== "documents" && chunksSheetOpen) {
      setChunksSheetOpen(false);
    }
  }, [hubTab, chunksSheetOpen]);

  useEffect(() => {
    if (
      chunksSheetOpen &&
      (!selected || !canInspectChunks(selected))
    ) {
      setChunksSheetOpen(false);
    }
  }, [chunksSheetOpen, selected]);

  useEffect(() => {
    loadMoreAbortRef.current?.abort();
    loadMoreAbortRef.current = null;
    setChunksLoadingMore(false);
    if (!chunksSheetOpen || !selected || selectedStatus !== "ready") {
      if (!chunksSheetOpen) {
        loadedChunksKeyRef.current = null;
        setChunksView({ kind: "idle" });
      }
      return;
    }
    if (!isHubSourceType(selected.source_type)) {
      loadedChunksKeyRef.current = null;
      setChunksView({ kind: "idle" });
      return;
    }
    const sourceId = selected.source_id;
    const sourceType = selected.source_type;
    const identityKey = [
      sourceId,
      sourceType,
      selectedStatus,
      String(selectedChunkCount ?? ""),
      selectedUpdatedAt ?? "",
    ].join("\0");
    const selectionKey = `${identityKey}\0${String(chunksRetryToken)}`;
    // Keep already-loaded pages when the Documents tab is hidden; only skip fetch.
    // Drop pages that belong to a different selection identity.
    if (hubTab !== "documents") {
      if (
        loadedChunksKeyRef.current !== null &&
        !loadedChunksKeyRef.current.startsWith(`${identityKey}\0`)
      ) {
        loadedChunksKeyRef.current = null;
        setChunksView({ kind: "idle" });
      }
      return;
    }
    if (loadedChunksKeyRef.current === selectionKey) {
      return;
    }
    const controller = new AbortController();
    let active = true;
    setChunksView({ kind: "loading" });

    async function loadFirstPage() {
      const page = await fetchNextNonEmptyPage({
        listChunks: listChunksRef.current,
        baseUrl: apiBaseUrl,
        sourceId,
        sourceType,
        offset: 0,
        signal: controller.signal,
        maxEmptyWindows: maxEmptyWindowsForSelection(selectedChunkCount),
      });
      if (!active || controller.signal.aborted || page === null) {
        return;
      }
      if (page.chunks.length === 0) {
        loadedChunksKeyRef.current = selectionKey;
        setChunksView({ kind: "empty" });
        return;
      }
      loadedChunksKeyRef.current = selectionKey;
      setChunksView({
        kind: "ready",
        chunks: page.chunks,
        hasMore: page.hasMore,
        nextOffset: page.nextOffset,
        loadMoreError: null,
      });
    }

    void loadFirstPage().catch((error: unknown) => {
      if (!active || controller.signal.aborted) {
        return;
      }
      loadedChunksKeyRef.current = null;
      if (error instanceof ApiError && error.status === 404) {
        setChunksView({ kind: "not_found" });
        void refresh();
        return;
      }
      setChunksView({
        kind: "error",
        message: actionErrorMessage(error),
      });
    });
    return () => {
      active = false;
      controller.abort();
      loadMoreAbortRef.current?.abort();
    };
    // refresh is stable enough for a post-404 catalog reconcile; omit from deps
    // so a parent re-render does not re-download chunks.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed off catalog identity fields
  }, [
    apiBaseUrl,
    chunksSheetOpen,
    hubTab,
    selectedSourceId,
    selectedSourceType,
    selectedStatus,
    selectedChunkCount,
    selectedUpdatedAt,
    chunksRetryToken,
  ]);

  function retryChunksFetch() {
    loadedChunksKeyRef.current = null;
    setChunksRetryToken((token) => token + 1);
  }

  async function loadMoreChunks() {
    if (
      !selected ||
      selected.status !== "ready" ||
      chunksView.kind !== "ready" ||
      !chunksView.hasMore ||
      chunksLoadingMore ||
      !isHubSourceType(selected.source_type)
    ) {
      return;
    }
    const targetType = selected.source_type;
    const offset = chunksView.nextOffset;
    loadMoreAbortRef.current?.abort();
    const controller = new AbortController();
    loadMoreAbortRef.current = controller;
    setChunksLoadingMore(true);
    try {
      const page = await fetchNextNonEmptyPage({
        listChunks: listChunksRef.current,
        baseUrl: apiBaseUrl,
        sourceId: selected.source_id,
        sourceType: targetType,
        offset,
        signal: controller.signal,
        maxEmptyWindows: maxEmptyWindowsForSelection(selected.chunk_count),
      });
      if (controller.signal.aborted || page === null) {
        return;
      }
      setChunksView((prev) => {
        if (prev.kind !== "ready") {
          return prev;
        }
        // Dedup accidental re-delivery; index ties with different content stay.
        const seen = new Set(
          prev.chunks.map(
            (chunk) =>
              `${chunk.source_type}\0${chunk.source_id}\0${chunk.index}\0${chunk.content}`,
          ),
        );
        const appended = page.chunks.filter((chunk) => {
          const key = `${chunk.source_type}\0${chunk.source_id}\0${chunk.index}\0${chunk.content}`;
          if (seen.has(key)) {
            return false;
          }
          seen.add(key);
          return true;
        });
        return {
          kind: "ready",
          chunks: [...prev.chunks, ...appended],
          hasMore: page.hasMore,
          nextOffset: page.nextOffset,
          loadMoreError: null,
        };
      });
    } catch (error: unknown) {
      if (controller.signal.aborted) {
        return;
      }
      if (error instanceof ApiError && error.status === 404) {
        loadedChunksKeyRef.current = null;
        setChunksView({ kind: "not_found" });
        void refresh();
        return;
      }
      setChunksView((prev) => {
        if (prev.kind !== "ready") {
          return prev;
        }
        return {
          ...prev,
          loadMoreError: actionErrorMessage(error),
        };
      });
    } finally {
      if (loadMoreAbortRef.current === controller) {
        loadMoreAbortRef.current = null;
      }
      setChunksLoadingMore(false);
    }
  }

  function clearUploadInput() {
    setUploadFile(null);
    setUploadInputKey((key) => key + 1);
    setUploadDuplicates(null);
  }

  function clearReplaceInput() {
    setReplaceFile(null);
    setReplaceInputKey((key) => key + 1);
  }

  function selectDocument(sourceId: string) {
    if (sourceId === selectedId) {
      return;
    }
    setSelectedId(sourceId);
    setPreviewSourceId(null);
  }

  const setActionError = useCallback(
    (error: unknown) => {
      announce({
        kind: "error",
        message: actionErrorText(error),
      });
    },
    [announce],
  );

  function closeChunksSheet() {
    const restore = chunksSheetRestoreRef.current;
    setChunksSheetOpen(false);
    // Preview can mount a Download control under the sheet; restore the row
    // after DialogFrame's dismiss path so Escape focus stays on the opener.
    void Promise.resolve().then(() => {
      if (
        restore &&
        restore.isConnected &&
        !restore.hasAttribute("disabled") &&
        restore.getAttribute("aria-disabled") !== "true"
      ) {
        restore.focus();
      }
    });
  }

  function openChunksSheet(
    doc: CatalogDocumentResponse,
    restoreTarget: HTMLElement | null,
  ) {
    if (
      !canInspectChunks(doc) ||
      pendingDelete !== null ||
      uploadOpen ||
      drivePickerOpen
    ) {
      return;
    }
    chunksSheetRestoreRef.current = restoreTarget;
    setSelectedId(doc.source_id);
    setChunksSheetOpen(true);
  }

  function onDocumentRowActivate(
    doc: CatalogDocumentResponse,
    restoreTarget: HTMLElement | null,
  ) {
    if (pendingDelete !== null || uploadOpen || drivePickerOpen || chunksSheetOpen) {
      return;
    }
    setSelectedId(doc.source_id);
    if (isUploadDocument(doc) && doc.has_stored_content) {
      setFeedback({ kind: "idle" });
      setPreviewSourceId(doc.source_id);
    } else if (doc.source_id !== selectedId) {
      setPreviewSourceId(null);
    }
    if (canInspectChunks(doc)) {
      openChunksSheet(doc, restoreTarget);
    } else {
      setChunksSheetOpen(false);
    }
  }

  async function completeUpload(
    file: File,
    onDuplicate: UploadDocumentOptions["onDuplicate"] = "reject",
  ) {
    setUploadOpen(false);
    setUploading(true);
    setBusy(true);
    clearFeedback();
    try {
      const document = await upload({
        baseUrl: apiBaseUrl,
        file,
        onDuplicate,
      });
      const hints = document.possible_versions_of ?? [];
      clearUploadInput();
      const hintText =
        hints.length > 0
          ? ` Possible earlier versions: ${hints.join(", ")}.`
          : "";
      announce({
        kind: "success",
        message: `Uploaded ${document.file_name} (${document.chunk_count} chunk(s)). Source ID: ${document.source_id}.${hintText}`,
      });
      setHubTab("documents");
      await refresh();
      setSelectedId(document.source_id);
    } catch (error) {
      if (
        error instanceof ApiError &&
        error.code === "duplicate_content" &&
        error.candidates &&
        error.candidates.length > 0
      ) {
        setUploadDuplicates(error.candidates);
        announceUploadError(error.detail);
        setUploadOpen(true);
        return;
      }
      setUploadDuplicates(null);
      announceUploadError(actionErrorText(error));
      setUploadOpen(true);
    } finally {
      setUploading(false);
      setBusy(false);
    }
  }

  async function onUpload(event: FormEvent) {
    event.preventDefault();
    if (!constraints || !uploadFile) {
      return;
    }
    const file = uploadFile;
    setUploadError(null);
    setUploadDuplicates(null);
    const validated = validateUpload(file, constraints);
    if (!validated.ok) {
      announceUploadError(validated.message);
      return;
    }
    await completeUpload(file, "reject");
  }

  async function onKeepSeparateDuplicate() {
    if (!uploadFile) {
      return;
    }
    setUploadError(null);
    await completeUpload(uploadFile, "keep_separate");
  }

  async function onReplaceDuplicate(candidate: DuplicateContentCandidate) {
    if (!constraints || !uploadFile) {
      return;
    }
    const validated = validateUpload(uploadFile, constraints);
    if (!validated.ok) {
      announceUploadError(validated.message);
      return;
    }
    setUploadOpen(false);
    setUploading(true);
    setBusy(true);
    clearFeedback();
    try {
      const document = await replace({
        baseUrl: apiBaseUrl,
        sourceId: candidate.source_id,
        file: uploadFile,
      });
      clearUploadInput();
      announce({
        kind: "success",
        message: `Replaced ${document.file_name} (${document.chunk_count} chunk(s)). Source ID unchanged: ${document.source_id}`,
      });
      setHubTab("documents");
      await refresh();
      setSelectedId(document.source_id);
    } catch (error) {
      announceUploadError(actionErrorText(error));
      setUploadOpen(true);
    } finally {
      setUploading(false);
      setBusy(false);
    }
  }

  function onOpenDuplicate(candidate: DuplicateContentCandidate) {
    clearUploadInput();
    setUploadOpen(false);
    setUploadError(null);
    setHubTab("documents");
    setSelectedId(candidate.source_id);
  }

  async function onReplace(event: FormEvent) {
    event.preventDefault();
    if (!constraints || !selected) {
      return;
    }
    const validated = validateUpload(replaceFile, constraints);
    if (!validated.ok) {
      announce({ kind: "error", message: validated.message });
      return;
    }
    setBusy(true);
    clearFeedback();
    try {
      const document = await replace({
        baseUrl: apiBaseUrl,
        sourceId: selected.source_id,
        file: replaceFile!,
      });
      announce({
        kind: "success",
        message: `Replaced ${document.file_name} (${document.chunk_count} chunk(s)). Source ID unchanged: ${document.source_id}`,
      });
      clearReplaceInput();
      setPreviewRefreshToken((token) => token + 1);
      await refresh();
    } catch (error) {
      setActionError(error);
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(document: CatalogDocumentResponse) {
    setBusy(true);
    clearFeedback();
    try {
      await remove({
        baseUrl: apiBaseUrl,
        sourceId: document.source_id,
      });
      setPendingDelete(null);
      announce({
        kind: "success",
        message: `Deleted document ${document.source_id}.`,
      });
      setSelectedId((current) =>
        current === document.source_id ? null : current,
      );
      if (isDriveDocument(document)) {
        setDriveReloadToken((token) => token + 1);
      }
      if (isGitHubDocument(document)) {
        setGithubReloadToken((token) => token + 1);
      }
      if (isJiraDocument(document)) {
        setJiraReloadToken((token) => token + 1);
      }
      await refresh();
    } catch (error) {
      setPendingDelete(null);
      setActionError(error);
    } finally {
      setBusy(false);
    }
  }

  async function onDownloadDocument(document: CatalogDocumentResponse) {
    if (downloadPendingId !== null) {
      return;
    }
    setDownloadPendingId(document.source_id);
    setFeedback({ kind: "idle" });
    try {
      const response = await download({
        baseUrl: apiBaseUrl,
        sourceId: document.source_id,
      });
      triggerBrowserDownload(
        response.blob,
        response.fileName ?? document.file_name,
      );
    } catch (error) {
      setActionError(error);
    } finally {
      setDownloadPendingId(null);
    }
  }

  const documentsRetryable =
    catalog.kind === "error" || catalog.kind === "unavailable";
  const retryBusy =
    (Boolean(settingsError) && settingsLoading) ||
    (documentsRetryable && refreshing);

  const latestUpload = uploadedDocuments.reduce<string | null>(
    (latest, doc) => {
      if (!latest || Date.parse(doc.updated_at) > Date.parse(latest)) {
        return doc.updated_at;
      }
      return latest;
    },
    null,
  );
  const connectedCount =
    1 +
    (driveConnected ? 1 : 0) +
    (githubConnected ? 1 : 0) +
    (jiraConnected ? 1 : 0);

  if (catalog.kind === "loading") {
    return (
      <section className="kern-documents" aria-busy="true">
        <div className="kern-content-state">
          <LoadingState label="Loading documents" />
        </div>
      </section>
    );
  }

  if (catalog.kind === "unavailable") {
    return (
      <section className="kern-documents">
        <header className="kern-hub-head">
          <h1>Knowledge Hub</h1>
          <p className="kern-documents-lead">{HUB_LEDE}</p>
        </header>
        <div className="kern-content-state">
          <UnavailableState
            title="Backend unavailable"
            description="The documents API could not be reached. Start the FastAPI server and try again."
          >
            <Button variant="secondary" disabled={retryBusy} onClick={retryAll}>
              {retryBusy ? "Checking…" : "Retry"}
            </Button>
          </UnavailableState>
        </div>
      </section>
    );
  }

  return (
    <section className="kern-documents">
      <header className="kern-hub-head">
        <h1>Knowledge Hub</h1>
        <p className="kern-documents-lead">{HUB_LEDE}</p>
      </header>

      <div
        className="kern-hub-tabs"
        role="tablist"
        aria-label="Knowledge Hub sections"
      >
        <button
          className="kern-hub-tab"
          type="button"
          role="tab"
          id="hub-sources-tab"
          aria-selected={hubTab === "sources"}
          aria-controls="hub-sources-panel"
          onClick={() => setHubTab("sources")}
        >
          Sources
          <span className="kern-hub-tab-count">{connectedCount} connected</span>
        </button>
        <button
          className="kern-hub-tab"
          type="button"
          role="tab"
          id="hub-documents-tab"
          aria-selected={hubTab === "documents"}
          aria-controls="hub-documents-panel"
          onClick={() => setHubTab("documents")}
        >
          Documents
          <span className="kern-hub-tab-count">{documents.length}</span>
        </button>
      </div>

      {catalog.kind === "error" || settingsError ? (
        <div
          className="kern-settings-callout kern-settings-callout--error"
          role="alert"
          hidden={dialogOpen}
        >
          {catalog.kind === "error" ? <p>{catalog.message}</p> : null}
          {settingsError ? <p>{settingsError}</p> : null}
          <Button variant="secondary" disabled={retryBusy} onClick={retryAll}>
            {retryBusy ? "Checking…" : "Retry"}
          </Button>
        </div>
      ) : null}

      {feedback.kind !== "idle" ? (
        <div
          ref={feedbackRef}
          className={`kern-settings-callout kern-settings-callout--${feedback.kind === "success" ? "ok" : "error"}`}
          role={feedback.kind === "error" ? "alert" : "status"}
          tabIndex={-1}
          hidden={dialogOpen}
        >
          <p>{feedback.message}</p>
        </div>
      ) : null}

      <section
        className="kern-hub-panel"
        id="hub-sources-panel"
        role="tabpanel"
        aria-labelledby="hub-sources-tab"
        hidden={hubTab !== "sources"}
      >
        <div className="kern-hub-section-head">
          <h2>Connected sources</h2>
        </div>
        <div className="kern-source-grid">
          <article className="kern-source-card" aria-busy={uploading}>
            {uploading ? (
              <div className="kern-source-busy-overlay">
                <Loader label="Uploading files" size="sm" />
              </div>
            ) : null}
            <div className="kern-source-card-title">
              <div className="kern-source-name">
                <span className="kern-source-icon">
                  <UploadIcon />
                </span>
                <div>
                  <h3>File uploads</h3>
                  <p className="kern-source-kind">Local files</p>
                </div>
              </div>
              <span className="kern-source-status">Ready</span>
            </div>
            <div className="kern-source-metrics">
              <div>
                <span className="kern-metric-label">Documents</span>
                <span className="kern-metric-value">
                  {uploadedDocuments.length}
                </span>
              </div>
              <div>
                <span className="kern-metric-label">Latest upload</span>
                <span className="kern-metric-value">
                  {latestUpload ? (
                    <time dateTime={latestUpload}>
                      {formatTimestamp(latestUpload)}
                    </time>
                  ) : (
                    "None yet"
                  )}
                </span>
              </div>
            </div>
            <div className="kern-source-actions">
              <Button
                type="button"
                disabled={busy || !constraints}
                onClick={openUploadDialog}
              >
                <UploadIcon />
                Add files
              </Button>
            </div>
          </article>
          {driveConnected ? (
            <GoogleDrivePanel
              apiBaseUrl={apiBaseUrl}
              getStatus={getDriveStatus}
              syncNow={syncDrive}
              disconnect={disconnectDrive}
              onConnectionChange={setDriveConnected}
              onCatalogChange={() => {
                void refresh();
              }}
              reloadToken={driveReloadToken}
              oauthCallback={oauthCallback}
              onOAuthCallbackConsumed={() => {
                setOauthCallback(null);
              }}
              pickerOpen={drivePickerOpen}
              onPickerOpenChange={setPickerOpen}
            />
          ) : null}
          {githubConnected ? (
            <GitHubPanel
              apiBaseUrl={apiBaseUrl}
              getStatus={getGitHubStatus}
              syncNow={syncGitHubNow}
              disconnect={disconnectGitHubNow}
              onConnectionChange={setGithubConnected}
              onCatalogChange={() => {
                void refresh();
              }}
              reloadToken={githubReloadToken}
              oauthCallback={githubOauthCallback}
              onOAuthCallbackConsumed={() => {
                setGithubOauthCallback(null);
              }}
            />
          ) : null}
          {jiraConnected ? (
            <JiraPanel
              apiBaseUrl={apiBaseUrl}
              canManageConnectors={manageConnectors}
              getStatus={getJiraStatus}
              getConfiguration={getJiraConfiguration}
              putConfiguration={putJiraConfiguration}
              syncNow={syncJiraNow}
              disconnect={disconnectJiraNow}
              onConnectionChange={setJiraConnected}
              onCatalogChange={() => {
                void refresh();
              }}
              reloadToken={jiraReloadToken}
              oauthCallback={jiraOauthCallback}
              onOAuthCallbackConsumed={() => {
                setJiraOauthCallback(null);
              }}
            />
          ) : null}
        </div>
        <div className="kern-hub-section-head">
          <h2>Available connectors</h2>
          <p className="kern-hub-section-note">
            The card pattern scales without adding new page sections or forms.
          </p>
        </div>
        <div className="kern-available-grid">
          {!driveConnected ? (
            <GoogleDrivePanel
              apiBaseUrl={apiBaseUrl}
              getStatus={getDriveStatus}
              syncNow={syncDrive}
              disconnect={disconnectDrive}
              onConnectionChange={setDriveConnected}
              onCatalogChange={() => {
                void refresh();
              }}
              reloadToken={driveReloadToken}
              oauthCallback={oauthCallback}
              onOAuthCallbackConsumed={() => {
                setOauthCallback(null);
              }}
              pickerOpen={drivePickerOpen}
              onPickerOpenChange={setPickerOpen}
            />
          ) : null}
          {!githubConnected ? (
            <GitHubPanel
              apiBaseUrl={apiBaseUrl}
              getStatus={getGitHubStatus}
              syncNow={syncGitHubNow}
              disconnect={disconnectGitHubNow}
              onConnectionChange={setGithubConnected}
              onCatalogChange={() => {
                void refresh();
              }}
              reloadToken={githubReloadToken}
              oauthCallback={githubOauthCallback}
              onOAuthCallbackConsumed={() => {
                setGithubOauthCallback(null);
              }}
            />
          ) : null}
          {!jiraConnected ? (
            <JiraPanel
              apiBaseUrl={apiBaseUrl}
              canManageConnectors={manageConnectors}
              getStatus={getJiraStatus}
              getConfiguration={getJiraConfiguration}
              putConfiguration={putJiraConfiguration}
              syncNow={syncJiraNow}
              disconnect={disconnectJiraNow}
              onConnectionChange={setJiraConnected}
              onCatalogChange={() => {
                void refresh();
              }}
              reloadToken={jiraReloadToken}
              oauthCallback={jiraOauthCallback}
              onOAuthCallbackConsumed={() => {
                setJiraOauthCallback(null);
              }}
            />
          ) : null}
          {PLANNED_CONNECTORS.map((connector) => (
            <article className="kern-available-card" key={connector.name}>
              <span className="kern-source-icon">
                <PlannedIcon />
              </span>
              <div className="kern-available-copy">
                <h3>{connector.name}</h3>
                <p className="kern-source-kind">{connector.kind}</p>
              </div>
              <span className="kern-planned">Planned</span>
            </article>
          ))}
        </div>
      </section>

      <section
        className="kern-hub-panel"
        id="hub-documents-panel"
        role="tabpanel"
        aria-labelledby="hub-documents-tab"
        hidden={hubTab !== "documents"}
      >
        <div className="kern-hub-toolbar">
          <label className="kern-settings-field kern-hub-search-field">
            <span>Search</span>
            <input
              type="search"
              className="kern-settings-input"
              placeholder="Search documents"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <SoftSelect
            id="hub-source-filter"
            label="Source"
            value={sourceFilter}
            options={[...SOURCE_FILTERS]}
            onChange={(value) =>
              setSourceFilter(value as (typeof SOURCE_FILTERS)[number])
            }
          />
        </div>

        <div
          className="kern-documents-results"
          aria-live="polite"
          data-testid="documents-results"
        >
          {documents.length === 0 && catalog.kind === "ready" ? (
            <div className="kern-documents-results-empty">
              <EmptyState
                title="No uploaded documents"
                description={EMPTY_COPY}
              />
            </div>
          ) : visibleDocuments.length === 0 ? (
            <div className="kern-documents-results-empty">
              <EmptyState
                title="No matching documents"
                description="Try another search or source filter."
              />
            </div>
          ) : (
            <div className="kern-documents-table-wrap">
              <table className="kern-documents-table">
                <thead>
                  <tr>
                    <th scope="col">Document</th>
                    <th scope="col">Source</th>
                    <th scope="col">Status</th>
                    <th scope="col">Chunks</th>
                    <th scope="col">Updated</th>
                    <th scope="col">
                      <span className="visually-hidden">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {visibleDocuments.map((doc) => {
                    const selectedRow = doc.source_id === selected?.source_id;
                    const inspectable = canInspectChunks(doc);
                    const previewable =
                      isUploadDocument(doc) && Boolean(doc.has_stored_content);
                    return (
                      <tr
                        key={doc.source_id}
                        className={[
                          selectedRow ? "is-selected" : undefined,
                          inspectable || previewable
                            ? "kern-documents-row--inspectable"
                            : undefined,
                        ]
                          .filter(Boolean)
                          .join(" ") || undefined}
                        onClick={(event) => {
                          if (
                            (event.target as Element).closest(
                              ".kern-documents-delete",
                            )
                          ) {
                            return;
                          }
                          const rowButton = (
                            event.currentTarget as HTMLTableRowElement
                          ).querySelector<HTMLElement>(
                            ".kern-documents-row-button",
                          );
                          onDocumentRowActivate(doc, rowButton);
                        }}
                      >
                        <td>
                          <button
                            type="button"
                            className="kern-documents-row-button"
                            aria-pressed={selectedRow}
                            aria-description={
                              previewable
                                ? "Activate to preview this file"
                                : undefined
                            }
                            disabled={dialogOpen}
                            onClick={(event) => {
                              event.stopPropagation();
                              onDocumentRowActivate(doc, event.currentTarget);
                            }}
                          >
                            <span className="kern-doc-name">{doc.file_name}</span>
                            <span className="kern-doc-id">
                              {documentLocator(doc)}
                            </span>
                          </button>
                        </td>
                        <td>
                          <span className="kern-source-cell">
                            <span className="kern-mini-icon">
                              {isDriveDocument(doc) ? (
                                <DriveIcon />
                              ) : isGitHubDocument(doc) ? (
                                <GitHubMiniIcon />
                              ) : isJiraDocument(doc) ? (
                                <JiraIcon />
                              ) : (
                                <UploadIcon />
                              )}
                            </span>
                            {sourceLabel(doc.source_type)}
                          </span>
                        </td>
                        <td>
                          <span className={documentStatusClass(doc.status)}>
                            {doc.status}
                          </span>
                        </td>
                        <td>{doc.chunk_count}</td>
                        <td>
                          <time dateTime={doc.updated_at}>
                            {formatTimestamp(doc.updated_at)}
                          </time>
                        </td>
                        <td className="kern-documents-actions">
                          <button
                            type="button"
                            className="kern-documents-delete"
                            aria-label={`Delete ${doc.file_name}`}
                            disabled={busy || dialogOpen}
                            onClick={(event) => {
                              event.stopPropagation();
                              clearFeedback();
                              deleteRestoreRef.current = event.currentTarget;
                              setPendingDelete(doc);
                            }}
                          >
                            <svg
                              className="kern-documents-delete-icon"
                              viewBox="0 0 20 20"
                              fill="none"
                              aria-hidden="true"
                            >
                              <path
                                d="M7.5 4.5h5M5 6.5h10M8.25 6.5v7.25M11.75 6.5v7.25M7 6.5l.5 8.25h5l.5-8.25"
                                stroke="currentColor"
                                strokeWidth="1.4"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                              />
                            </svg>
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {selected ? (
          <div className="kern-documents-detail">
            <div className="kern-documents-detail-meta" data-testid="document-timestamps">
              <p>
                <span className="kern-metric-label">Created</span>{" "}
                <time dateTime={selected.created_at}>
                  {formatTimestamp(selected.created_at)}
                </time>
              </p>
              <p>
                <span className="kern-metric-label">Updated</span>{" "}
                <time dateTime={selected.updated_at}>
                  {formatTimestamp(selected.updated_at)}
                </time>
              </p>
            </div>
            {isUploadDocument(selected) && !selected.has_stored_content ? (
              <p className="kern-settings-hint" role="status">
                {selected.status === "pending"
                  ? "This document is still pending. If that does not change, delete it and upload again."
                  : "Original file is unavailable for preview or download."}
              </p>
            ) : null}
            {selected.error_summary ? (
              <div
                className="kern-settings-callout kern-settings-callout--warn"
                role="status"
              >
                <p>{selected.error_summary}</p>
              </div>
            ) : null}
            {previewSourceId === selected.source_id &&
            isUploadDocument(selected) &&
            selected.has_stored_content ? (
              <DocumentViewer
                sourceId={selected.source_id}
                fileName={selected.file_name}
                contentFormat={selected.content_format ?? ""}
                baseUrl={apiBaseUrl}
                refreshToken={previewRefreshToken}
                getContent={getContent}
                downloadPending={downloadPendingId === selected.source_id}
                onDownload={() => {
                  void onDownloadDocument(selected);
                }}
                onError={setActionError}
              />
            ) : null}
          </div>
        ) : visibleDocuments.length > 0 ? (
          <p className="kern-settings-hint">
            Select a document to see details or replace it
          </p>
        ) : null}

        {selected && isUploadDocument(selected) ? (
          <form className="kern-documents-form" onSubmit={onReplace}>
            <fieldset
              className="kern-settings-fieldset"
              disabled={busy || dialogOpen || !constraints}
            >
              <legend>Replace</legend>
              <p className="kern-settings-help">
                Keeps source ID {selected.source_id} and replaces stored chunks.
                File name is ignored for identity.
              </p>
              <label className="kern-settings-field">
                <span>Replacement file</span>
                <input
                  key={replaceInputKey}
                  type="file"
                  accept={accept}
                  className="kern-settings-input"
                  onChange={(event: ChangeEvent<HTMLInputElement>) => {
                    setReplaceFile(event.target.files?.[0] ?? null);
                  }}
                />
              </label>
              <Button type="submit" disabled={busy || !replaceFile}>
                Replace
              </Button>
            </fieldset>
          </form>
        ) : null}
      </section>

      <DocumentChunksSheet
        open={chunksSheetOpen}
        document={selected}
        chunksView={chunksView}
        loadingMore={chunksLoadingMore}
        restoreFocusRef={chunksSheetRestoreRef}
        onDismiss={closeChunksSheet}
        onRetry={retryChunksFetch}
        onLoadMore={() => {
          void loadMoreChunks();
        }}
      />

      <DialogFrame
        open={uploadOpen}
        titleId="hub-upload-title"
        descriptionId={uploadError ? "hub-upload-error" : undefined}
        panelClassName="kern-hub-upload-dialog"
        dismissDisabled={busy}
        onDismiss={() => {
          setUploadOpen(false);
          setUploadError(null);
          clearUploadInput();
        }}
      >
        <h2 id="hub-upload-title" className="kern-dialog-title">
          Upload files
        </h2>
        <p className="kern-dialog-body">
          Files become part of the shared document catalog. A system-managed
          source ID is assigned automatically.
        </p>
        {uploadError ? (
          <div
            ref={uploadErrorRef}
            id="hub-upload-error"
            className="kern-settings-callout kern-settings-callout--error"
            role="alert"
            tabIndex={-1}
          >
            <p>{uploadError}</p>
          </div>
        ) : null}
        {uploadDuplicates ? (
          <div
            className="kern-documents-form"
            role="group"
            aria-label="Duplicate document choices"
          >
            <p className="kern-settings-hint">
              {uploadFile ? (
                <>
                  Selected:{" "}
                  <span
                    className="kern-documents-duplicate-selected"
                    title={uploadFile.name}
                  >
                    {uploadFile.name}
                  </span>
                  . Choose how to handle the match.
                </>
              ) : (
                "Choose how to handle the match."
              )}
            </p>
            <ul className="kern-documents-duplicate-list">
              {uploadDuplicates.map((candidate) => (
                <li
                  key={`${candidate.source_type}:${candidate.source_id}`}
                  className="kern-documents-duplicate-item"
                >
                  <div className="kern-drive-item-copy">
                    <strong title={candidate.file_name}>
                      {candidate.file_name}
                    </strong>
                    <span className="kern-drive-item-meta">
                      {sourceLabel(candidate.source_type)}
                      {" · "}
                      {formatTimestamp(candidate.updated_at)}
                    </span>
                  </div>
                  <div className="kern-documents-duplicate-actions">
                    <Button
                      variant="secondary"
                      disabled={busy}
                      aria-label={`Open existing ${candidate.file_name}`}
                      onClick={() => onOpenDuplicate(candidate)}
                    >
                      Open
                    </Button>
                    {candidate.source_type === "knowledge_document" ? (
                      <Button
                        variant="secondary"
                        disabled={busy || !uploadFile}
                        aria-label={`Replace ${candidate.file_name}`}
                        onClick={() => {
                          void onReplaceDuplicate(candidate);
                        }}
                      >
                        Replace
                      </Button>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
            <div className="kern-dialog-actions">
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => {
                  setUploadOpen(false);
                  setUploadError(null);
                  clearUploadInput();
                }}
              >
                Cancel
              </Button>
              <Button
                disabled={busy || !uploadFile}
                onClick={() => {
                  void onKeepSeparateDuplicate();
                }}
              >
                Keep separate
              </Button>
            </div>
          </div>
        ) : (
          <form className="kern-documents-form" onSubmit={onUpload}>
            <label className="kern-settings-field">
              <span>Document file</span>
              <input
                key={uploadInputKey}
                type="file"
                accept={accept}
                className="kern-settings-input"
                onChange={(event: ChangeEvent<HTMLInputElement>) => {
                  setUploadFile(event.target.files?.[0] ?? null);
                }}
              />
              {uploadFile ? (
                <p className="kern-settings-hint">Selected: {uploadFile.name}</p>
              ) : null}
            </label>
            <div className="kern-dialog-actions">
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => {
                  setUploadOpen(false);
                  setUploadError(null);
                  clearUploadInput();
                }}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={busy || !uploadFile}>
                Upload new
              </Button>
            </div>
          </form>
        )}
      </DialogFrame>

      <ConfirmDialog
        open={pendingDelete !== null}
        title="Delete document"
        description={
          pendingDelete ? deleteDocumentDescription(pendingDelete) : ""
        }
        confirmLabel="Delete"
        tone="danger"
        busy={busy}
        restoreFocusRef={deleteRestoreRef}
        onCancel={() => {
          setPendingDelete(null);
        }}
        onConfirm={() => {
          if (pendingDelete && !busy) {
            void onDelete(pendingDelete);
          }
        }}
      />
    </section>
  );
}
