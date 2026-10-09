import type { ErrorCode, ErrorEnvelope } from "./types";

const base = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://127.0.0.1:8000";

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
  const url = `${base}${path}${query.size ? `?${query}` : ""}`;

  const headers: Record<string, string> = { Accept: "application/json" };
  const token = tokenProvider();
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(url, { headers });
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
