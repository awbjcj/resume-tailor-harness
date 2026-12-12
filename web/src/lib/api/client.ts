import createClient from "openapi-fetch";

import type { paths } from "./schema";
import { rememberTaskDestination, taskDestinationForLocation, withTaskDestination } from "@/lib/task-continuation";

const TOKEN_KEY = "resume-tailor-harness-token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}
export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}
export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}
export function withTokenParam(path: string): string {
  const token = getToken();
  if (!token) return path;
  const hashIndex = path.indexOf("#");
  const beforeHash = hashIndex === -1 ? path : path.slice(0, hashIndex);
  const hash = hashIndex === -1 ? "" : path.slice(hashIndex);
  const separator = beforeHash.includes("?") ? "&" : "?";
  return `${beforeHash}${separator}token=${encodeURIComponent(token)}${hash}`;
}

export function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// Absolute same-origin base. The schema paths already start with "/api", so we
// only need the origin. Using window.location.origin (rather than "" or "/")
// keeps requests same-origin in the browser and yields an absolute URL under
// jsdom/Node fetch, which rejects relative URLs as "Invalid URL".
const baseUrl = typeof window !== "undefined" ? window.location.origin : "";
export function apiUrl(path: string): string {
  return new URL(path, baseUrl || "http://localhost").toString();
}
// Defer to globalThis.fetch at call time (not capture-at-construct): lets MSW —
// which patches the global in test setup after this module loads — intercept.
export const api = createClient<paths>({
  baseUrl,
  fetch: (request: Request) => globalThis.fetch(request),
});

api.use({
  onRequest({ request }) {
    if (typeof document !== "undefined") request.headers.set("Accept-Language", document.documentElement.lang || "en");
    for (const [name, value] of Object.entries(authHeaders())) {
      request.headers.set(name, value);
    }
    return request;
  },
});

api.use({
  onResponse({ request, response }) {
    const path = new URL(request.url).pathname;
    if (
      response.status === 401 &&
      path !== "/api/auth/login" &&
      typeof window !== "undefined" &&
      window.location.pathname !== "/login"
    ) {
      const destination = taskDestinationForLocation(window.location.pathname, window.location.search, window.location.hash);
      rememberTaskDestination(destination);
      window.location.assign(withTaskDestination("/login", destination));
    }
    return response;
  },
});

type ErrorEnvelope = { error?: { code: string; message: string; details?: unknown } };

/** Preserve machine-readable errors without retaining the request or its body. */
export class ApiError extends Error {
  readonly code: string;
  readonly details: unknown;

  constructor(error: ErrorEnvelope["error"]) {
    super(error?.message ?? "Request failed");
    this.name = "ApiError";
    this.code = error?.code ?? "HTTP_ERROR";
    this.details = error?.details;
  }
}

type ApiResult<T> = { data?: T; error?: unknown; response?: Response };

/** An HTTP error can have an empty body, just like a successful 204. */
export async function unwrap<T>(p: Promise<ApiResult<T>>): Promise<T> {
  const { data, error, response } = await p;
  if (response?.ok === false || error) {
    const env = error as ErrorEnvelope;
    throw new ApiError(env?.error);
  }
  return data as T;
}

/** A short download capability also lets the native PDF viewer keep filenames. */
export async function createDownloadUrl(path: string, signal?: AbortSignal): Promise<string> {
  const link = await unwrap(
    api.POST("/api/auth/link-token", { body: { purpose: "download" }, signal }),
  );
  const url = new URL(apiUrl(path));
  url.searchParams.set("token", link.token);
  return url.toString();
}

/** Mint a purpose-bound capability immediately before a browser download. */
export async function openDownload(path: string): Promise<void> {
  window.location.assign(await createDownloadUrl(path));
}

interface PageEnvelope<T> {
  data: T[];
  pagination: { totalPages: number };
}

/**
 * Fetch every page of a paginated board endpoint (the API caps pageSize at 200),
 * so client-side filtering sees all rows. Page 1 reveals totalPages; only then
 * are the remaining pages requested, so single-page boards cost one request.
 */
export async function fetchAllPages<T>(
  getPage: (page: number) => Promise<ApiResult<unknown>>,
): Promise<T[]> {
  const first = (await unwrap(getPage(1))) as PageEnvelope<T>;
  const all = [...first.data];
  for (let page = 2; page <= first.pagination.totalPages; page++) {
    const next = (await unwrap(getPage(page))) as PageEnvelope<T>;
    all.push(...next.data);
  }
  return all;
}
