import type { ErrorCode, ErrorEnvelope } from "./types";

// Relative by default. In development Vite proxies /api, /health and /ready to the backend
// (vite.config.ts), so the browser makes a same-origin request and CORS never enters it; in a
// deployment the frontend is served alongside the API. VITE_API_URL overrides for a split
// origin, which is the case that needs EDGEWISE_CORS_ORIGINS set on the backend.
const base = (import.meta.env.VITE_API_URL as string | undefined) ?? "";

/** A failure the UI branches on. `code` is the machine code, never the prose. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: ErrorCode | "network" | "unexpected",
    message: string,
    readonly requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/**
 * The auth boundary (Wave 1 record 2.4). A bearer token is attached when one exists. In
 * development the API runs with EDGEWISE_AUTH_MODE=disabled and no token is needed, so none is
 * sent. Clerk replaces this provider in Phase 10; the views do not change.
 */
export type TokenProvider = () => string | null;

const storedToken: TokenProvider = () => {
  try {
    return window.localStorage.getItem("edgewise.token");
  } catch {
    return null; // storage can be blocked; absence of a token is a valid state
  }
};

let tokenProvider: TokenProvider = storedToken;

export function setTokenProvider(provider: TokenProvider | null): void {
  tokenProvider = provider ?? storedToken;
}

export async function apiGet<T>(path: string, params?: Record<string, string | undefined>): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== "") query.set(key, value);
  }
  return request<T>("GET", `${path}${query.size ? `?${query}` : ""}`);
}

/**
 * The dashboard's only writes (revision 2.14): create and freeze a dataset, start a backtest --
 * the three granted procedures behind POST /api/eval-datasets, .../freeze and /api/backtests.
 * There is deliberately no write that captures from venues or calls the model.
 */
export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  return request<T>("POST", path, body);
}

async function request<T>(method: "GET" | "POST", pathAndQuery: string, body?: unknown): Promise<T> {
  const url = `${base}${pathAndQuery}`;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const token = tokenProvider();
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(url, body === undefined ? { headers } : { method, headers, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "network", "The API could not be reached.");
  }

  if (response.ok) return (await response.json()) as T;

  let envelope: ErrorEnvelope | null = null;
  try {
    envelope = (await response.json()) as ErrorEnvelope;
  } catch {
    // not our envelope (a proxy, a crash page): fall through to a generic error
  }
  if (envelope?.error?.code) {
    throw new ApiError(response.status, envelope.error.code, envelope.error.message, envelope.error.request_id);
  }
  throw new ApiError(response.status, "unexpected", `The API answered ${response.status}.`);
}
