import { apiRequest, type ApiRequestOptions } from "@/lib/api/client";
import type { components } from "@/lib/api/generated/schema";

export type GoogleDriveStatusResponse =
  components["schemas"]["GoogleDriveStatusResponse"];
export type GoogleDriveSyncResponse =
  components["schemas"]["GoogleDriveSyncResponse"];
export type GoogleDriveBrowsePageResponse =
  components["schemas"]["GoogleDriveBrowsePageResponse"];
export type GoogleDriveBrowseItemResponse =
  components["schemas"]["GoogleDriveBrowseItemResponse"];
export type GoogleDriveSelectionResponse =
  components["schemas"]["GoogleDriveSelectionResponse"];
export type GoogleDriveSelectedItemResponse =
  components["schemas"]["GoogleDriveSelectedItemResponse"];

/** A first whole-folder sync fetches, extracts, and embeds every file. */
export const CONNECTOR_SYNC_TIMEOUT_MS = 300_000;

/** PUT selection validates each Drive ID; 200 items can exceed the default 10s. */
export const GOOGLE_DRIVE_SELECTION_TIMEOUT_MS = 120_000;

/**
 * Hub connect/list must outlive the server Jira budget so curated timeout
 * Problem Details reach the browser (#669). PAT connect probes twice at 30s;
 * list may refresh OAuth (20s) then call Jira (30s).
 */
export const JIRA_HUB_REQUEST_TIMEOUT_MS = 75_000;

export const GOOGLE_DRIVE_SELECTION_ITEM_MAX = 100;

export const GOOGLE_DRIVE_OAUTH_START_PATH =
  "/api/v1/connectors/google-drive/oauth/start";

export function googleDriveOAuthStartUrl(baseUrl: string): string {
  return `${baseUrl.replace(/\/$/, "")}${GOOGLE_DRIVE_OAUTH_START_PATH}`;
}

export type GetGoogleDriveStatusOptions = {
  baseUrl: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

export type SyncGoogleDriveOptions = GetGoogleDriveStatusOptions;
export type DisconnectGoogleDriveOptions = GetGoogleDriveStatusOptions;
export type GetGoogleDriveSelectionOptions = GetGoogleDriveStatusOptions;

export type ListGoogleDriveItemsOptions = GetGoogleDriveStatusOptions & {
  parentId?: string;
  kind?: "folders" | "files";
  query?: string;
  pageToken?: string | null;
};

export type CreateGoogleDriveFolderOptions = GetGoogleDriveStatusOptions & {
  name: string;
  parentId?: string | null;
};

export type PutGoogleDriveSelectionOptions = GetGoogleDriveStatusOptions & {
  selection: GoogleDriveSelectionResponse;
};

function itemsPath(options: ListGoogleDriveItemsOptions): string {
  const params = new URLSearchParams();
  if (options.parentId) {
    params.set("parent_id", options.parentId);
  }
  if (options.kind) {
    params.set("kind", options.kind);
  }
  if (options.query) {
    params.set("query", options.query);
  }
  if (options.pageToken) {
    params.set("page_token", options.pageToken);
  }
  const query = params.toString();
  return `/api/v1/connectors/google-drive/items${query ? `?${query}` : ""}`;
}

/**
 * Load Drive SA flags and user OAuth connection from
 * ``GET /api/v1/connectors/google-drive``.
 */
export async function getGoogleDriveStatus(
  options: GetGoogleDriveStatusOptions,
): Promise<GoogleDriveStatusResponse> {
  const request = options.request ?? apiRequest;
  return request<GoogleDriveStatusResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/google-drive",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Browse Drive folders or files via
 * ``GET /api/v1/connectors/google-drive/items``.
 */
export async function listGoogleDriveItems(
  options: ListGoogleDriveItemsOptions,
): Promise<GoogleDriveBrowsePageResponse> {
  const request = options.request ?? apiRequest;
  return request<GoogleDriveBrowsePageResponse>({
    baseUrl: options.baseUrl,
    path: itemsPath(options),
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Create a Drive folder via
 * ``POST /api/v1/connectors/google-drive/folders``.
 */
export async function createGoogleDriveFolder(
  options: CreateGoogleDriveFolderOptions,
): Promise<GoogleDriveBrowseItemResponse> {
  const request = options.request ?? apiRequest;
  return request<GoogleDriveBrowseItemResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/google-drive/folders",
    method: "POST",
    body: {
      name: options.name,
      parent_id: options.parentId ?? null,
    },
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Load saved Drive roots via
 * ``GET /api/v1/connectors/google-drive/selection``.
 */
export async function getGoogleDriveSelection(
  options: GetGoogleDriveSelectionOptions,
): Promise<GoogleDriveSelectionResponse> {
  const request = options.request ?? apiRequest;
  return request<GoogleDriveSelectionResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/google-drive/selection",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Replace saved Drive roots via
 * ``PUT /api/v1/connectors/google-drive/selection``.
 */
export async function putGoogleDriveSelection(
  options: PutGoogleDriveSelectionOptions,
): Promise<GoogleDriveSelectionResponse> {
  const request = options.request ?? apiRequest;
  return request<GoogleDriveSelectionResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/google-drive/selection",
    method: "PUT",
    body: {
      folders: options.selection.folders ?? [],
      files: options.selection.files ?? [],
    },
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? GOOGLE_DRIVE_SELECTION_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/**
 * Synchronize the connected user grant via
 * ``POST /api/v1/connectors/google-drive/sync``.
 */
export async function syncGoogleDrive(
  options: SyncGoogleDriveOptions,
): Promise<GoogleDriveSyncResponse> {
  const request = options.request ?? apiRequest;
  return request<GoogleDriveSyncResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/google-drive/sync",
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? CONNECTOR_SYNC_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/**
 * Revoke and delete the stored user grant via
 * ``DELETE /api/v1/connectors/google-drive``.
 */
export async function disconnectGoogleDrive(
  options: DisconnectGoogleDriveOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<undefined>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/google-drive",
    method: "DELETE",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/** Presentation-safe GitHub OAuth connection status (mirrors Drive). */
export type GitHubLastSyncResponse = {
  synced_at: string;
  new_count: number;
  updated_count: number;
  unchanged_count: number;
  failed_count: number;
  removed_count?: number;
};

export type GitHubStatusResponse = {
  configured: boolean;
  available: boolean;
  connected: boolean;
  oauth_ready: boolean;
  account_login: string | null;
  document_count: number;
  owner: string | null;
  repo: string | null;
  project_owner?: string | null;
  project_number?: number | null;
  last_sync: GitHubLastSyncResponse | null;
  reauthorization_required: boolean;
  connection_state: string;
  sync_scope?: string | null;
  setup_required?: boolean;
};

export type GitHubSyncResponse = components["schemas"]["GitHubSyncResponse"];

export type GitHubRepoItemResponse = {
  owner: string;
  name: string;
  full_name: string;
  private: boolean;
};

export type GitHubRepoPageResponse = {
  items: GitHubRepoItemResponse[];
  has_next: boolean;
  page: number;
};

export type GitHubProjectItemResponse = {
  owner_login: string;
  number: number;
  title: string;
};

export type GitHubProjectPageResponse = {
  items: GitHubProjectItemResponse[];
  next_cursor: string | null;
};

export type GitHubRepoTargetPayload = {
  owner: string;
  repo: string;
  ref?: string;
  include_prefixes?: string[];
  exclude_prefixes?: string[];
  extensions?: string[] | null;
  filename_globs?: string[] | null;
};

export type GitHubSelectionResponse = {
  owner: string | null;
  repo: string | null;
  project_owner: string | null;
  project_number: number | null;
  connector_id?: string | null;
  repositories?: GitHubRepoTargetPayload[];
};

export const GITHUB_OAUTH_START_PATH =
  "/api/v1/connectors/github/oauth/start";

export function githubOAuthStartUrl(baseUrl: string): string {
  return `${baseUrl.replace(/\/$/, "")}${GITHUB_OAUTH_START_PATH}`;
}

export type GetGitHubStatusOptions = {
  baseUrl: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  request?: typeof apiRequest;
};

export type SyncGitHubOptions = GetGitHubStatusOptions;
export type DisconnectGitHubOptions = GetGitHubStatusOptions;
export type GetGitHubSelectionOptions = GetGitHubStatusOptions;
export type ListGitHubReposOptions = GetGitHubStatusOptions & {
  page?: number;
};
export type ListGitHubProjectsOptions = GetGitHubStatusOptions & {
  ownerLogin: string;
  after?: string | null;
};
export type PutGitHubSelectionOptions = GetGitHubStatusOptions & {
  selection: {
    owner?: string | null;
    repo?: string | null;
    project_owner?: string | null;
    project_number?: number | null;
    repositories?: GitHubRepoTargetPayload[];
  };
};

/**
 * Load GitHub OAuth connection status from ``GET /api/v1/connectors/github``.
 */
export async function getGitHubStatus(
  options: GetGitHubStatusOptions,
): Promise<GitHubStatusResponse> {
  const request = options.request ?? apiRequest;
  return request<GitHubStatusResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/github",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * List repositories for the Hub picker via
 * ``GET /api/v1/connectors/github/repos``.
 */
export async function listGitHubRepos(
  options: ListGitHubReposOptions,
): Promise<GitHubRepoPageResponse> {
  const request = options.request ?? apiRequest;
  const page = options.page ?? 1;
  return request<GitHubRepoPageResponse>({
    baseUrl: options.baseUrl,
    path: `/api/v1/connectors/github/repos?page=${encodeURIComponent(String(page))}`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * List ProjectV2 projects for a login via
 * ``GET /api/v1/connectors/github/projects``.
 */
export async function listGitHubProjects(
  options: ListGitHubProjectsOptions,
): Promise<GitHubProjectPageResponse> {
  const request = options.request ?? apiRequest;
  const params = new URLSearchParams({
    owner_login: options.ownerLogin,
  });
  if (options.after) {
    params.set("after", options.after);
  }
  return request<GitHubProjectPageResponse>({
    baseUrl: options.baseUrl,
    path: `/api/v1/connectors/github/projects?${params.toString()}`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Load the saved GitHub selection via
 * ``GET /api/v1/connectors/github/selection``.
 */
export async function getGitHubSelection(
  options: GetGitHubSelectionOptions,
): Promise<GitHubSelectionResponse> {
  const request = options.request ?? apiRequest;
  return request<GitHubSelectionResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/github/selection",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Replace the saved GitHub selection via
 * ``PUT /api/v1/connectors/github/selection``.
 */
export async function putGitHubSelection(
  options: PutGitHubSelectionOptions,
): Promise<GitHubSelectionResponse> {
  const request = options.request ?? apiRequest;
  return request<GitHubSelectionResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/github/selection",
    method: "PUT",
    body: options.selection,
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Synchronize the connected GitHub grant via
 * ``POST /api/v1/connectors/github/sync``.
 */
export async function syncGitHub(
  options: SyncGitHubOptions,
): Promise<GitHubSyncResponse> {
  const request = options.request ?? apiRequest;
  return request<GitHubSyncResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/github/sync",
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? CONNECTOR_SYNC_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/**
 * Revoke and delete the stored GitHub grant via
 * ``DELETE /api/v1/connectors/github``.
 */
export async function disconnectGitHub(
  options: DisconnectGitHubOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<undefined>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/github",
    method: "DELETE",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

export type JiraStatusResponse = components["schemas"]["JiraStatusResponse"];
export type JiraSiteResponse = components["schemas"]["JiraSiteResponse"];
export type JiraSiteListResponse = components["schemas"]["JiraSiteListResponse"];
export type JiraProjectItemResponse =
  components["schemas"]["JiraProjectItemResponse"];
export type JiraProjectPageResponse =
  components["schemas"]["JiraProjectPageResponse"];
export type JiraSelectionResponse =
  components["schemas"]["JiraSelectionResponse"];
export type JiraSyncResponse = components["schemas"]["JiraSyncResponse"];

export type JiraConfigurationResponse =
  components["schemas"]["JiraConfigurationResponse"];

export const JIRA_OAUTH_START_PATH = "/api/v1/connectors/jira/oauth/start";
export const JIRA_CONFIGURATION_PATH =
  "/api/v1/connectors/jira/configuration";

export function jiraOAuthStartUrl(baseUrl: string): string {
  return `${baseUrl.replace(/\/$/, "")}${JIRA_OAUTH_START_PATH}`;
}

export type GetJiraStatusOptions = GetGitHubStatusOptions;
export type ListJiraSitesOptions = GetJiraStatusOptions;
export type GetJiraSelectionOptions = GetJiraStatusOptions;
export type SyncJiraOptions = GetJiraStatusOptions;
export type DisconnectJiraOptions = GetJiraStatusOptions;
export type GetJiraConfigurationOptions = GetJiraStatusOptions;
export type PutJiraSiteOptions = GetJiraStatusOptions & { cloudId: string };
export type ListJiraProjectsOptions = GetJiraStatusOptions & {
  startAt?: number;
};
export type PutJiraSelectionOptions = GetJiraStatusOptions & {
  projectKeys: string[];
};
export type SubmitJiraPatOptions = GetJiraStatusOptions & {
  pat: string;
};
export type PutJiraConfigurationOptions = GetJiraStatusOptions & {
  edition: "cloud" | "data_center";
  /** Jira Data Center base URL; null/omitted for Cloud. */
  jiraBaseUrl?: string | null;
  expectedVersion: number;
};

/** Load Jira connection status from ``GET /api/v1/connectors/jira``. */
export async function getJiraStatus(
  options: GetJiraStatusOptions,
): Promise<JiraStatusResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraStatusResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/jira",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/** List Jira sites the grant can read via ``GET /api/v1/connectors/jira/sites``. */
export async function listJiraSites(
  options: ListJiraSitesOptions,
): Promise<JiraSiteListResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraSiteListResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/jira/sites",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? JIRA_HUB_REQUEST_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/** Select the Jira site via ``PUT /api/v1/connectors/jira/site``. */
export async function putJiraSite(
  options: PutJiraSiteOptions,
): Promise<JiraSelectionResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraSelectionResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/jira/site",
    method: "PUT",
    body: { cloud_id: options.cloudId },
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/** List projects on the selected site via ``GET /api/v1/connectors/jira/projects``. */
export async function listJiraProjects(
  options: ListJiraProjectsOptions,
): Promise<JiraProjectPageResponse> {
  const request = options.request ?? apiRequest;
  const startAt = options.startAt ?? 0;
  return request<JiraProjectPageResponse>({
    baseUrl: options.baseUrl,
    path: `/api/v1/connectors/jira/projects?start_at=${encodeURIComponent(String(startAt))}`,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? JIRA_HUB_REQUEST_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/** Load the saved Jira site and projects via ``GET /api/v1/connectors/jira/selection``. */
export async function getJiraSelection(
  options: GetJiraSelectionOptions,
): Promise<JiraSelectionResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraSelectionResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/jira/selection",
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/** Replace the saved project keys via ``PUT /api/v1/connectors/jira/selection``. */
export async function putJiraSelection(
  options: PutJiraSelectionOptions,
): Promise<JiraSelectionResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraSelectionResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/jira/selection",
    method: "PUT",
    body: { project_keys: options.projectKeys },
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/** Synchronize the selected Jira projects via ``POST /api/v1/connectors/jira/sync``. */
export async function syncJira(
  options: SyncJiraOptions,
): Promise<JiraSyncResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraSyncResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/jira/sync",
    method: "POST",
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? CONNECTOR_SYNC_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/** Delete the Jira grant and synced documents via ``DELETE /api/v1/connectors/jira``. */
export async function disconnectJira(
  options: DisconnectJiraOptions,
): Promise<void> {
  const request = options.request ?? apiRequest;
  await request<undefined>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/jira",
    method: "DELETE",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Submit a write-only Data Center Hub PAT via ``POST /api/v1/connectors/jira/pat``.
 * The token is sent once in the body and must never be logged or stored client-side.
 */
export async function submitJiraPat(
  options: SubmitJiraPatOptions,
): Promise<JiraStatusResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraStatusResponse>({
    baseUrl: options.baseUrl,
    path: "/api/v1/connectors/jira/pat",
    method: "POST",
    body: { pat: options.pat },
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? JIRA_HUB_REQUEST_TIMEOUT_MS,
  } satisfies ApiRequestOptions);
}

/**
 * Load Hub Jira edition/URL via ``GET /api/v1/connectors/jira/configuration``.
 */
export async function getJiraConfiguration(
  options: GetJiraConfigurationOptions,
): Promise<JiraConfigurationResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraConfigurationResponse>({
    baseUrl: options.baseUrl,
    path: JIRA_CONFIGURATION_PATH,
    method: "GET",
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}

/**
 * Persist Hub Jira edition/URL with CAS via
 * ``PUT /api/v1/connectors/jira/configuration``.
 */
export async function putJiraConfiguration(
  options: PutJiraConfigurationOptions,
): Promise<JiraConfigurationResponse> {
  const request = options.request ?? apiRequest;
  return request<JiraConfigurationResponse>({
    baseUrl: options.baseUrl,
    path: JIRA_CONFIGURATION_PATH,
    method: "PUT",
    body: {
      edition: options.edition,
      base_url: options.jiraBaseUrl ?? null,
      expected_version: options.expectedVersion,
    },
    signal: options.signal,
    timeoutMs: options.timeoutMs,
  } satisfies ApiRequestOptions);
}
