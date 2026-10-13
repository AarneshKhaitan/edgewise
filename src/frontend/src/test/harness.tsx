import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import App from "../App";
import type {
  DiscrepancyDetail,
  DiscrepancyPage,
  ErrorEnvelope,
  FeedsHealth,
  Me,
  SessionDetail,
  SessionPage,
} from "../api/types";
import errUnauthenticated from "@fixtures/error.unauthenticated.json";
import errForbidden from "@fixtures/error.forbidden.json";
import errNotFound from "@fixtures/error.not_found.json";
import errUnavailable from "@fixtures/error.unavailable.json";
import errNotImplemented from "@fixtures/error.not_implemented.json";
import errInvalidCursor from "@fixtures/error.invalid_cursor.json";
import errUnknownFilter from "@fixtures/error.unknown_filter.json";
import errValidation from "@fixtures/error.validation.json";
import meAnalyst from "@fixtures/me.analyst.json";
import mePending from "@fixtures/me.pending.json";
import mePrivileged from "@fixtures/me.privileged.json";
import health from "@fixtures/health.ok.json";
import ready from "@fixtures/ready.ok.json";

// The fixtures are the contract's examples; typing them here makes tsc fail the build if a
// fixture and the hand-written types ever disagree.
export const ME: Record<"analyst" | "privileged" | "pending", Me> = {
  analyst: meAnalyst as Me,
  privileged: mePrivileged as Me,
  pending: mePending as Me,
};
export const ERRORS: Record<string, ErrorEnvelope> = {
  401: errUnauthenticated as ErrorEnvelope,
  403: errForbidden as ErrorEnvelope,
  404: errNotFound as ErrorEnvelope,
  501: errNotImplemented as ErrorEnvelope,
  503: errUnavailable as ErrorEnvelope,
};

export interface Reply {
  status?: number;
  body: unknown;
}
export type Handler = Reply | ((url: URL, init?: RequestInit) => Reply);
export type Handlers = Record<string, Handler>;

export const ok = (body: unknown): Reply => ({ body });
export const fail = (status: 401 | 403 | 404 | 501 | 503): Reply => ({ status, body: ERRORS[status] });

/** A 422 carrying one of the contract's machine codes. */
export const unprocessable = (code: "invalid_cursor" | "unknown_filter" | "validation_failed"): Reply => ({
  status: 422,
  body: { invalid_cursor: errInvalidCursor, unknown_filter: errUnknownFilter, validation_failed: errValidation }[code],
});

/** Stub fetch with fixture replies keyed by pathname. An unhandled request fails the test loudly. */
export interface SentRequest {
  url: URL;
  method: string;
  body: unknown;
}

export function mockApi(handlers: Handlers): { calls: URL[]; requests: SentRequest[] } {
  const calls: URL[] = [];
  const requests: SentRequest[] = [];
  const all: Handlers = {
    "/api/me": ok(ME.analyst),
    "/health": ok(health),
    "/ready": ok(ready),
    ...handlers,
  };
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    // The client calls relative paths (Vite proxies them in development), so resolve against a
    // base the way a browser does rather than requiring an absolute URL.
    const url = new URL(String(input), "http://localhost");
    calls.push(url);
    requests.push({ url, method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const handler = all[url.pathname];
    if (!handler) throw new Error(`unhandled request in test: ${url.pathname}`);
    const reply = typeof handler === "function" ? handler(url, init) : handler;
    return new Response(JSON.stringify(reply.body), {
      status: reply.status ?? 200,
      headers: { "Content-Type": "application/json" },
    });
  });
  return { calls, requests };
}

/** Make the network itself fail, as when the API is down. */
export function mockNetworkDown(): void {
  vi.stubGlobal("fetch", async () => {
    throw new TypeError("Failed to fetch");
  });
}

/** Render the app at a path. The QueryClient is returned so a test can force a refresh. */
export function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } });
  const result = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...result, client };
}

export type { DiscrepancyDetail, DiscrepancyPage, FeedsHealth, SessionDetail, SessionPage };
