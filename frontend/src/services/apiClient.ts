import type { AuthTokenResponse } from "../types/auth";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000";

// Keep access token strictly in JS memory; refresh token lives in an HttpOnly cookie.
let inMemoryAccessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function parseErrorMessage(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as {
      detail?: string | Array<{ msg?: string; loc?: Array<string | number> }>;
    };
    if (typeof data.detail === "string") {
      return data.detail;
    }
    if (Array.isArray(data.detail) && data.detail.length > 0) {
      return data.detail
        .map((item) => item.msg || "Validation error")
        .join(" ");
    }
  } catch {
    // Ignore non-JSON error bodies and fall back to status text
  }
  return response.statusText || `Request failed with HTTP ${response.status}`;
}

async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) {
    return refreshPromise;
  }

  refreshPromise = (async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!response.ok) {
        setAccessToken(null);
        return null;
      }
      const data = (await response.json()) as AuthTokenResponse;
      setAccessToken(data.access_token);
      return data.access_token;
    } catch {
      setAccessToken(null);
      return null;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

interface RequestOptions extends RequestInit {
  skipAuthRefresh?: boolean;
}

export async function authorizedFetch(
  path: string,
  options: RequestOptions = {}
): Promise<Response> {
  const { skipAuthRefresh = false, headers, ...rest } = options;

  const buildHeaders = (token: string | null): Headers => {
    const nextHeaders = new Headers(headers);
    if (!nextHeaders.has("Content-Type") && rest.body && !(rest.body instanceof FormData)) {
      nextHeaders.set("Content-Type", "application/json");
    }
    if (token) {
      nextHeaders.set("Authorization", `Bearer ${token}`);
    }
    return nextHeaders;
  };

  let response = await fetch(`${API_BASE_URL}${path}`, {
    ...rest,
    credentials: "include",
    headers: buildHeaders(inMemoryAccessToken),
  });

  if (response.status === 401 && !skipAuthRefresh && !rest.signal?.aborted) {
    const nextToken = await refreshAccessToken();
    if (nextToken) {
      response = await fetch(`${API_BASE_URL}${path}`, {
        ...rest,
        credentials: "include",
        headers: buildHeaders(nextToken),
      });
    }
  }

  return response;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const response = await authorizedFetch(path, options);

  if (!response.ok) {
    const message = await parseErrorMessage(response);
    throw new ApiError(message, response.status);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}
