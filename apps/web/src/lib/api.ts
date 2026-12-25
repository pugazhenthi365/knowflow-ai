import { type ApiErrorDetail, isApiErrorBody, REQUEST_ID_HEADER } from "@knowflow/shared";

/** A failed API call, carrying the server's error code and request ID for support. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly details: ApiErrorDetail[];

  constructor(status: number, code: string, message: string, requestId: string | null, details: ApiErrorDetail[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }

  /** The server's message for one field, if validation failed on it. */
  fieldError(field: string): string | undefined {
    return this.details.find((d) => d.field === field)?.message;
  }
}

const CSRF_HEADER = "X-CSRF-Token";
// Production uses the __Host- prefixed name (Secure cookies); development the plain one.
const CSRF_COOKIES = ["__Host-kf_csrf", "kf_csrf"];
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export function readCsrfCookie(): string | null {
  const jar = new Map(
    document.cookie
      .split(";")
      .map((part) => part.trim().split("="))
      .filter((pair): pair is [string, string] => pair.length === 2 && Boolean(pair[0]))
      .map(([k, v]) => [k, decodeURIComponent(v)] as const),
  );
  for (const name of CSRF_COOKIES) {
    const value = jar.get(name);
    if (value) return value;
  }
  return null;
}

async function ensureCsrfToken(): Promise<string> {
  const existing = readCsrfCookie();
  if (existing) return existing;
  const res = await fetch("/api/auth/csrf", { credentials: "same-origin" });
  const body = (await res.json().catch(() => null)) as { csrf_token?: string } | null;
  return readCsrfCookie() ?? body?.csrf_token ?? "";
}

interface RequestOptions {
  body?: unknown;
  /** Non-2xx statuses whose body is still a normal response (e.g. readiness returns 503 when degraded). */
  acceptStatuses?: number[];
  signal?: AbortSignal;
}

async function send(method: string, path: string, options: RequestOptions): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json" };
  // The browser sets the multipart boundary for FormData itself.
  const isForm = options.body instanceof FormData;
  if (options.body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  if (UNSAFE.has(method)) headers[CSRF_HEADER] = await ensureCsrfToken();
  try {
    return await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      headers,
      ...(options.body !== undefined ? { body: isForm ? (options.body as FormData) : JSON.stringify(options.body) } : {}),
      ...(options.signal ? { signal: options.signal } : {}),
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError(0, "NETWORK_ERROR", "Cannot reach the KnowFlow AI server.", null);
  }
}

/**
 * Call the API. The app and API share one origin (Vite proxy locally, a hosting rewrite in
 * production), so the HTTP-only session cookie is sent automatically. State-changing requests
 * carry the CSRF token from the readable CSRF cookie; if the server rejects it (for example the
 * cookie expired), a fresh token is fetched and the request is retried once.
 */
export async function apiRequest<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
  let response = await send(method, path, options);
  if (response.status === 403 && UNSAFE.has(method)) {
    const peek = (await response.clone().json().catch(() => null)) as unknown;
    if (isApiErrorBody(peek) && peek.error.code === "CSRF_FAILED") {
      await fetch("/api/auth/csrf", { credentials: "same-origin" });
      response = await send(method, path, options);
    }
  }

  const requestId = response.headers.get(REQUEST_ID_HEADER);
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);

  if (response.ok || options.acceptStatuses?.includes(response.status)) {
    if (body === null) {
      throw new ApiError(response.status, "INVALID_RESPONSE", "The server sent an unreadable response.", requestId);
    }
    return body as T;
  }
  if (isApiErrorBody(body)) {
    const { code, message, request_id, details } = body.error;
    throw new ApiError(response.status, code, message, request_id ?? requestId, details ?? []);
  }
  throw new ApiError(response.status, "HTTP_ERROR", `The server responded with status ${response.status}.`, requestId);
}

export function apiGet<T>(path: string, options: Omit<RequestOptions, "body"> = {}): Promise<T> {
  return apiRequest<T>("GET", path, options);
}

export const apiPost = <T>(path: string, body?: unknown) => apiRequest<T>("POST", path, { body });
export const apiPatch = <T>(path: string, body?: unknown) => apiRequest<T>("PATCH", path, { body });
export const apiPut = <T>(path: string, body?: unknown) => apiRequest<T>("PUT", path, { body });
export const apiDelete = <T = void>(path: string) => apiRequest<T>("DELETE", path);
