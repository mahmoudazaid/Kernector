import {
  apiRequest,
  apiRequestBlob,
  type ApiRequestOptions,
} from "@/lib/api/client";
import type { components } from "@/lib/api/generated/schema";

export type CatalogDocumentResponse =
  components["schemas"]["CatalogDocumentResponse"];
export type CreatedDocumentResponse =
  components["schemas"]["CreatedDocumentResponse"];
export type DocumentListResponse =
  components["schemas"]["DocumentListResponse"];
export type DocumentChunkResponse =
  components["schemas"]["DocumentChunkResponse"];
export type DocumentChunkListResponse =
  components["schemas"]["DocumentChunkListResponse"];
export type HubSourceType = components["schemas"]["HubSourceType"];
export type OnDuplicate = "reject" | "keep_separate";

/** Uploads and document byte reads routinely exceed the default 10s timeout. */
export const DOCUMENT_MUTATION_TIMEOUT_MS = 120_000;
/** Alias kept honest for preview/download transfers of non-trivial PDFs. */
export const DOCUMENT_READ_TIMEOUT_MS = DOCUMENT_MUTATION_TIMEOUT_MS;

/** Chunk inspect can page many records; allow longer than the default 10s. */
export const DOCUMENT_CHUNKS_TIMEOUT_MS = 60_000;

/** Default page size for ``GET .../chunks`` (matches the HTTP default). */
export const DOCUMENT_CHUNKS_PAGE_SIZE = 50;

/** Cap empty-window auto-advance so corrupt sources cannot spin unbounded. */
export const DOCUMENT_CHUNKS_MAX_EMPTY_WINDOWS = 5;

export type ListDocumentsOptions = {
  baseUrl: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

export type ListDocumentChunksOptions = {
  baseUrl: string;
  sourceId: string;
  /** Hub catalog ``source_type`` (validated server-side as HubSourceType). */
  sourceType: HubSourceType;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

export type UploadDocumentOptions = {
  baseUrl: string;
  file: File | Blob;
  fileName?: string;
  onDuplicate?: OnDuplicate;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

export type UpdateDocumentVersionOptions = UploadDocumentOptions & {
  sourceId: string;
};

export type DeleteDocumentOptions = {
  baseUrl: string;
  sourceId: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

export type DocumentBlobOptions = {
  baseUrl: string;
  sourceId: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  requestBlob?: typeof apiRequestBlob;
};

function filePart(
  file: File | Blob,
  fileName?: string,
): File | Blob {
  if (fileName && !(file instanceof File)) {
    return new File([file], fileName);
  }
  return file;
}

/**
 * List uploaded documents from ``GET /api/v1/documents``.
 */
export async function listDocuments(
  options: ListDocumentsOptions,
): Promise<DocumentListResponse> {
  const request = options.request ?? apiRequest;
  return request<DocumentListResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/documents",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * List stored chunks for one document via
 * ``GET /api/v1/documents/{source_id}/chunks?source_type=``.
 */
export async function listDocumentChunks(
  options: ListDocumentChunksOptions,
): Promise<DocumentChunkListResponse> {
  const request = options.request ?? apiRequest;
  const params = new URLSearchParams({ source_type: options.sourceType });
  if (options.limit != null) {
    params.set("limit", String(options.limit));
  }
  if (options.offset != null) {
    params.set("offset", String(options.offset));
  }
  return request<DocumentChunkListResponse>({
    baseUrl: options.baseUrl,
    path: `/api/v1/documents/${encodeURIComponent(options.sourceId)}/chunks?${params.toString()}`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? DOCUMENT_CHUNKS_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/**
 * Upload a new document via multipart ``POST /api/v1/documents``.
 */
export async function uploadDocument(
  options: UploadDocumentOptions,
): Promise<CreatedDocumentResponse> {
  const request = options.request ?? apiRequest;
  const form = new FormData();
  const name =
    options.fileName ??
    (options.file instanceof File ? options.file.name : "upload.bin");
  form.append("file", filePart(options.file, name), name);
  if (options.onDuplicate) {
    form.append("on_duplicate", options.onDuplicate);
  }
  return request<CreatedDocumentResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/documents",
    method: "POST",
    body: form,
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? DOCUMENT_MUTATION_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/**
 * Confirm a document version via multipart
 * ``POST /api/v1/documents/{source_id}/version``.
 */
export async function updateDocumentVersion(
  options: UpdateDocumentVersionOptions,
): Promise<CatalogDocumentResponse> {
  const request = options.request ?? apiRequest;
  const form = new FormData();
  const name =
    options.fileName ??
    (options.file instanceof File ? options.file.name : "upload.bin");
  form.append("file", filePart(options.file, name), name);
  return request<CatalogDocumentResponse>({
    baseUrl: options.baseUrl,
    path: `/api/v1/documents/${encodeURIComponent(options.sourceId)}/version`,
    method: "POST",
    body: form,
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? DOCUMENT_MUTATION_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/**
 * Delete a document via ``DELETE /api/v1/documents/{source_id}``.
 */
export async function deleteDocument(
  options: DeleteDocumentOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<undefined>({
    baseUrl: options.baseUrl,
    path: `/api/v1/documents/${encodeURIComponent(options.sourceId)}`,
    method: "DELETE",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? DOCUMENT_MUTATION_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/**
 * Fetch original upload bytes for inline preview.
 */
export async function getDocumentContent(options: DocumentBlobOptions) {
  const requestBlob = options.requestBlob ?? apiRequestBlob;
  return requestBlob({
    baseUrl: options.baseUrl,
    path: `/api/v1/documents/${encodeURIComponent(options.sourceId)}/content`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? DOCUMENT_READ_TIMEOUT_MS,
  });
}

/**
 * Fetch original upload bytes for download (attachment disposition).
 */
export async function downloadDocument(options: DocumentBlobOptions) {
  const requestBlob = options.requestBlob ?? apiRequestBlob;
  return requestBlob({
    baseUrl: options.baseUrl,
    path: `/api/v1/documents/${encodeURIComponent(options.sourceId)}/download`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? DOCUMENT_READ_TIMEOUT_MS,
  });
}
