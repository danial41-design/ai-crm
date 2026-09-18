const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";

export function apiUrl(path: string): string {
  return `${API}${path}`;
}

/** Origin of the API, for URLs the backend returns as a path (e.g. webhook targets). */
export function apiOrigin(): string {
  try {
    return new URL(API).origin;
  } catch {
    return API;
  }
}

export function getToken() { return typeof window === "undefined" ? null : localStorage.getItem("crm_token") ?? sessionStorage.getItem("crm_token"); }

function getRefreshToken(): string | null {
  return typeof window === "undefined" ? null : localStorage.getItem("crm_refresh_token") ?? sessionStorage.getItem("crm_refresh_token");
}

export type AuthTokens = { access_token: string; refresh_token: string };

/** An API failure with its safe response body preserved for contextual UI.
 *
 * Most callers only need `message`.  A few recoverable cases, such as a
 * duplicate contact, need the tenant-scoped id supplied by the backend to let
 * the operator open the existing card instead of guessing which one it is.
 */
export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly data: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function storeTokens(tokens: AuthTokens, persistent = true): void {
  if (typeof window !== "undefined") {
    const target = persistent ? localStorage : sessionStorage;
    const stale = persistent ? sessionStorage : localStorage;
    stale.removeItem("crm_token");
    stale.removeItem("crm_refresh_token");
    target.setItem("crm_token", tokens.access_token);
    target.setItem("crm_refresh_token", tokens.refresh_token);
  }
}

export function clearToken(): void {
  if (typeof window !== "undefined") {
    localStorage.removeItem("crm_token");
    localStorage.removeItem("crm_refresh_token");
    sessionStorage.removeItem("crm_token");
    sessionStorage.removeItem("crm_refresh_token");
  }
}

let refreshPromise: Promise<string | null> | null = null;

function redirectToLogin(): void {
  if (typeof window !== "undefined" && window.location.pathname !== "/login") {
    window.location.pathname = "/login";
  }
}

async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    const refreshToken = getRefreshToken();
    if (!refreshToken) return null;
    const response = await fetch(`${API}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!response.ok) return null;
    const tokens = (await response.json()) as AuthTokens;
    storeTokens(tokens);
    return tokens.access_token;
  })()
    .catch(() => null)
    .finally(() => {
      refreshPromise = null;
    });
  return refreshPromise;
}

export function logout(router?: { push: (href: string) => void }): void {
  clearToken();
  if (router) {
    router.push("/login");
  }
}

// ZAKAZ_ERROR_MESSAGE_ARRAY_FIX_V1
function errorMessage(data: unknown): string {
  if (!data || typeof data !== "object") return "Request failed";
  const payload = data as { detail?: unknown; message?: unknown };
  if (typeof payload.message === "string") return payload.message;
  if (typeof payload.detail === "string") return payload.detail;
  // FastAPI/Pydantic 422 validation errors: detail is an array of
  // {loc, msg, type} objects — join their human-readable messages.
  if (Array.isArray(payload.detail)) {
    const messages = payload.detail
      .map((item) => {
        if (item && typeof item === "object" && "msg" in item) {
          const entry = item as { loc?: unknown; msg?: unknown };
          const field = Array.isArray(entry.loc) ? entry.loc[entry.loc.length - 1] : undefined;
          const msg = typeof entry.msg === "string" ? entry.msg : "";
          return field ? `${field}: ${msg}` : msg;
        }
        return typeof item === "string" ? item : "";
      })
      .filter(Boolean);
    if (messages.length) return messages.join("; ");
  }
  if (payload.detail && typeof payload.detail === "object") {
    const detail = payload.detail as { message?: unknown };
    if (typeof detail.message === "string") return detail.message;
  }
  return "Request failed";
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const request = (token: string | null) => {
    const headers = new Headers(init.headers);
    headers.set("Content-Type", "application/json");
    if (token) headers.set("Authorization", `Bearer ${token}`);
    return fetch(apiUrl(path), { ...init, headers });
  };

  let response = await request(getToken());
  const isAuthRequest = path === "/auth/login" || path === "/auth/register" || path === "/auth/refresh";
  if (response.status === 401 && !isAuthRequest) {
    const token = await refreshAccessToken();
    if (token) {
      response = await request(token);
    } else {
      clearToken();
      redirectToLogin();
      throw new Error("Сессия истекла. Войдите снова.");
    }
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(errorMessage(data), response.status, data);
  return data as T;
}

export type ServerEvent = {
  id: number;
  event: string;
  data: Record<string, unknown>;
};

export async function readExecutionStream(
  executionId: string,
  onEvent: (event: ServerEvent) => void,
  signal?: AbortSignal,
  resumeAfter = 0,
): Promise<number> {
  const request = (token: string | null) => {
    const headers = new Headers({ Accept: "text/event-stream" });
    if (token) headers.set("Authorization", `Bearer ${token}`);
    if (resumeAfter > 0) headers.set("Last-Event-ID", String(resumeAfter));
    return fetch(`${API}/ai/stream/${executionId}`, { headers, signal });
  };
  let response = await request(getToken());
  if (response.status === 401) {
    const token = await refreshAccessToken();
    if (token) {
      response = await request(token);
    } else {
      clearToken();
      redirectToLogin();
      throw new Error("Сессия истекла. Войдите снова.");
    }
  }
  if (!response.ok || !response.body) {
    const data: unknown = await response.json().catch(() => ({}));
    throw new Error(errorMessage(data));
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let lastId = resumeAfter;
  while (true) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      let event = "message";
      let id = lastId;
      const dataLines: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("id:")) id = Number(line.slice(3).trim());
        else if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
      }
      if (!dataLines.length || !Number.isFinite(id)) continue;
      const data = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
      lastId = id;
      onEvent({ id, event, data });
    }
    if (done) break;
  }
  return lastId;
}

/** Upload files as multipart.
 *
 * Separate from `api()` because that helper forces `Content-Type: application/json`.
 * Multipart needs the browser to set the header itself so it can add the boundary;
 * setting it by hand produces a body the server cannot parse.
 */
export async function apiUpload<T>(path: string, form: FormData): Promise<T> {
  const request = (token: string | null) => {
    const headers = new Headers();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    return fetch(`${API}${path}`, { method: "POST", body: form, headers });
  };

  let response = await request(getToken());
  if (response.status === 401) {
    const token = await refreshAccessToken();
    if (token) {
      response = await request(token);
    } else {
      clearToken();
      redirectToLogin();
      throw new Error("Сессия истекла. Войдите снова.");
    }
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(errorMessage(data));
  return data as T;
}

/** Download a protected file and hand it to the browser as a save.
 *
 * The endpoint needs an Authorization header, so a plain <a href> cannot reach it;
 * the response is fetched, turned into a blob URL and clicked programmatically.
 */
export async function apiDownload(path: string, fileName: string): Promise<void> {
  const request = (token: string | null) => {
    const headers = new Headers();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    return fetch(`${API}${path}`, { headers });
  };

  let response = await request(getToken());
  if (response.status === 401) {
    const token = await refreshAccessToken();
    if (!token) {
      clearToken();
      redirectToLogin();
      throw new Error("Сессия истекла. Войдите снова.");
    }
    response = await request(token);
  }
  if (!response.ok) {
    throw new Error(errorMessage(await response.json().catch(() => ({}))));
  }

  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
