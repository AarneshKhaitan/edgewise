/**
 * Development-only fixture API (`npm run dev:fixtures`).
 *
 * Serves the published contract examples in docs/api/fixtures under the same relative paths the
 * client already calls (/api/..., /health, /ready), so the UI can be built and reviewed without the
 * Python API, a database or any venue. It is mounted as Vite middleware *before* the proxy, and only
 * when EDGEWISE_FIXTURE_API=true; `npm run dev` is unchanged and still proxies to 127.0.0.1:8000.
 *
 * It mirrors the fixture readers in src/backend/app/api/fixture_readers.py where they define
 * behaviour (live-only feed, newest first, exact case-insensitive event filter, nominal market,
 * unknown filters are 422, limit > 200 is 422, an opaque cursor bound to its filters), and adds
 * one thing the backend fixture reader does not: a *scenario* switch, so every state the contract
 * documents -- queued/running/failed/deferred/done, unresolved, 401/403/404/422/501/503, a dropped
 * network, a slow response -- can be put on screen on purpose. Scenarios are chosen in the
 * in-app panel (src/dev/ScenarioPanel.tsx) and travel as a cookie.
 *
 * Nothing here is used by a production build or by the tests.
 */
import { readFileSync } from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import { join } from "node:path";

export const SCENARIO_COOKIE = "edgewise-scenario";

export interface Scenario {
  me: "analyst" | "privileged" | "pending" | "401" | "501" | "503" | "network";
  feed: "page" | "all-states" | "explanations" | "empty" | "invalid-cursor" | "refresh-fails" | "403" | "422" | "503";
  report: "fixture" | "403" | "404" | "503";
  health: "fixture" | "dropped-feed" | "empty" | "503";
  sessions: "fixture" | "empty" | "503";
  analytics: "ok" | "insufficient" | "unavailable" | "503";
  ready: "ok" | "degraded" | "unavailable" | "network";
  latency: "0" | "1500";
}

export const DEFAULT_SCENARIO: Scenario = {
  me: "privileged", // the demo's identity: every page, including dataset administration
  feed: "all-states",
  report: "fixture",
  health: "fixture",
  sessions: "fixture",
  analytics: "ok",
  ready: "ok",
  latency: "0",
};

type Json = Record<string, unknown>;
type Next = (err?: unknown) => void;

const MAX_LIMIT = 200;
const DEFAULT_LIMIT = 50;
const NOMINAL_MARKET = "moneyline"; // as fixture_readers.NOMINAL_MARKET

export function createFixtureApi(fixturesDir: string) {
  const load = (name: string): Json => JSON.parse(readFileSync(join(fixturesDir, name), "utf8")) as Json;
  // Re-read on every request so editing a fixture shows up on reload.
  const fx = () => ({
    page: load("discrepancies.page.json"),
    explanations: load("discrepancies.explanations.page.json"),
    empty: load("discrepancies.empty.json"),
    details: ["discrepancy.detail.json", "discrepancy.explained.json", "discrepancy.explained-unresolved.json", "discrepancy.explanation-deferred.json"].map(load),
    feeds: load("feeds.health.json"),
    sessions: load("sessions.list.json"),
    captureRequests: load("capture-requests.list.json"),
    sessionDetails: ["sessions.sealed.json", "sessions.failed.json"].map(load),
    backtests: load("backtests.list.json"),
    backtestDetails: ["queued", "running", "completed", "partial", "failed", "aborted"].map((s) => load(`backtest.${s}.json`)),
    analytics: { ok: load("analytics.ok.json"), insufficient: load("analytics.insufficient.json"), unavailable: load("analytics.unavailable.json") },
    datasets: load("evaldatasets.list.json"),
    datasetDetails: ["evaldataset.draft.json", "evaldataset.frozen.json"].map(load),
    me: { analyst: load("me.analyst.json"), privileged: load("me.privileged.json"), pending: load("me.pending.json") },
    health: load("health.ok.json"),
    ready: { ok: load("ready.ok.json"), degraded: load("ready.degraded.json"), unavailable: load("ready.unavailable.json") },
    errors: {
      401: load("error.unauthenticated.json"),
      403: load("error.forbidden.json"),
      404: load("error.not_found.json"),
      422: load("error.validation.json"),
      501: load("error.not_implemented.json"),
      503: load("error.unavailable.json"),
      unknown_filter: load("error.unknown_filter.json"),
      invalid_cursor: load("error.invalid_cursor.json"),
      limit_too_large: load("error.limit_too_large.json"),
    } as Record<string, Json>,
  });

  // "refresh-fails": the first feed request succeeds, every later one is a 503, so the view has
  // data in hand when a refresh fails. Reset whenever the scenario cookie changes.
  let lastCookie = "";
  let feedRequests = 0;

  return async function fixtureApi(req: IncomingMessage, res: ServerResponse, next: Next) {
    const url = new URL(req.url ?? "/", "http://fixture.local");
    const path = url.pathname;
    if (!(path === "/health" || path === "/ready" || path.startsWith("/api/"))) return next();

    const cookie = readCookie(req.headers.cookie, SCENARIO_COOKIE) ?? "";
    if (cookie !== lastCookie) {
      lastCookie = cookie;
      feedRequests = 0;
    }
    const s = parseScenario(cookie);
    const f = fx();
    const metadata = () => ({ ...(f.page.metadata as Json), generated_at: new Date().toISOString() });

    const send = (status: number, body: unknown) => {
      res.statusCode = status;
      res.setHeader("Content-Type", "application/json");
      res.setHeader("X-Request-Id", "fixture");
      res.setHeader("X-Edgewise-Source", "fixture-api");
      res.end(JSON.stringify(body));
    };
    const error = (status: number, key?: string) => send(status, f.errors[key ?? String(status)]);
    const dropConnection = () => req.socket.destroy();

    if (s.latency !== "0") await new Promise((r) => setTimeout(r, Number(s.latency)));
    // The dashboard's only writes (revision 2.14): create/freeze a dataset and start a backtest.
    const WRITES = [
      /^\/api\/eval-datasets$/,
      /^\/api\/eval-datasets\/[^/]+\/freeze$/,
      /^\/api\/backtests$/,
      /^\/api\/capture-requests$/,
    ];
    if (req.method !== "GET" && !(req.method === "POST" && WRITES.some((w) => w.test(path)))) return error(501);

    // --- unauthenticated routes -------------------------------------------------------------------
    if (path === "/health") return send(200, f.health);
    if (path === "/ready") {
      if (s.ready === "network") return dropConnection();
      return send(s.ready === "unavailable" ? 503 : 200, f.ready[s.ready]);
    }

    // --- the auth boundary, as app/api/auth.py ---------------------------------------------------
    if (s.me === "network") return dropConnection();
    if (s.me === "401" || s.me === "501" || s.me === "503") return error(Number(s.me));
    if (path === "/api/me") return send(200, f.me[s.me]);
    if (s.me === "pending") return error(403); // a pending analyst is denied protected data

    // --- discrepancies ---------------------------------------------------------------------------
    if (path === "/api/discrepancies") {
      feedRequests += 1;
      const unknown = [...url.searchParams.keys()].find((k) => !["event", "market", "from", "to", "cursor", "limit"].includes(k));
      if (unknown) return error(422, "unknown_filter");
      const limit = Number(url.searchParams.get("limit") ?? DEFAULT_LIMIT);
      if (!Number.isInteger(limit) || limit < 1) return error(422);
      if (limit > MAX_LIMIT) return error(422, "limit_too_large");
      if (s.feed === "403" || s.feed === "503") return error(Number(s.feed));
      if (s.feed === "422") return error(422);
      if (s.feed === "refresh-fails" && feedRequests > 1) return error(503);

      const items = feedItems(s.feed, f).filter((d) => matches(d, url.searchParams));
      const scope = filterScope(url.searchParams);
      const cursor = url.searchParams.get("cursor");
      let start = 0;
      if (cursor) {
        if (s.feed === "invalid-cursor") return error(422, "invalid_cursor");
        const decoded = decodeCursor(cursor);
        if (!decoded || decoded.scope !== scope) return error(422, "invalid_cursor");
        start = decoded.offset;
      }
      // "page" and "invalid-cursor" paginate in threes so "Load more" has something to do.
      const size = s.feed === "page" || s.feed === "invalid-cursor" ? Math.min(limit, 3) : limit;
      const chunk = items.slice(start, start + size);
      const more = start + size < items.length;
      return send(200, { metadata: metadata(), items: chunk, next_cursor: more ? encodeCursor(scope, start + size) : null });
    }

    const detailMatch = path.match(/^\/api\/discrepancies\/([^/]+)$/);
    if (detailMatch) {
      if (s.report !== "fixture") return error(Number(s.report));
      const id = decodeURIComponent(detailMatch[1]);
      const detail = f.details.find((d) => d.id === id);
      if (detail) return send(200, { ...detail, metadata: metadata() });
      // A listed discrepancy with no detail fixture: the summary is the detail minus attribution,
      // and attribution is null because none of those jobs is done (B19).
      const summary = allSummaries(f).find((d) => d.id === id && d.explanation_state !== "done");
      if (summary) return send(200, { metadata: metadata(), ...summary, attribution: null });
      return error(404);
    }

    // --- feed health -----------------------------------------------------------------------------
    if (path === "/api/feeds/health") {
      if (s.health === "503") return error(503);
      if (s.health === "empty") return send(200, { metadata: metadata(), venues: [] });
      if (s.health === "dropped-feed") return send(200, { metadata: metadata(), venues: DROPPED_FEED });
      const venues = (f.feeds.venues as Json[]).map((v) =>
        v.last_success_at === null && v.rejection_rate === null ? { ...v, state: "unknown" } : v,
      ); // BR-05, as without_data_is_unknown()
      return send(200, { metadata: metadata(), venues });
    }

    // --- capture requests (revision 2.14 row 5): recorded intent only, never a capture -----------
    if (path === "/api/capture-requests") {
      if (req.method === "GET") return send(200, f.captureRequests);
      if (s.me !== "privileged") return error(403);
      const queued = (f.captureRequests.items as Json[]).find((r) => r.state === "requested");
      return send(202, queued); // the fixture's own queued request; nothing is captured
    }

    // --- sessions --------------------------------------------------------------------------------
    if (path === "/api/sessions") {
      if (s.sessions === "503") return error(503);
      if (s.sessions === "empty") return send(200, { metadata: metadata(), items: [], next_cursor: null });
      return send(200, { metadata: metadata(), items: f.sessions.items, next_cursor: null });
    }
    const sessionMatch = path.match(/^\/api\/sessions\/([^/]+)$/);
    if (sessionMatch) {
      if (s.sessions === "503") return error(503);
      const id = decodeURIComponent(sessionMatch[1]);
      const session = (f.sessions.items as Json[]).find((x) => x.id === id);
      if (!session || s.sessions === "empty") return error(404);
      const detail = f.sessionDetails.find((d) => (d.session as Json).id === id);
      // as FixtureSessionReader.get: a session with no counts fixture has recorded nothing yet
      const counts = detail?.counts ?? {
        attempts: 0,
        results: 0,
        responses: 0,
        failed_results: 0,
        no_result_at_seal: session.state === "sealed" ? 0 : null,
      };
      return send(200, { metadata: metadata(), session, counts });
    }

    // --- evaluation (revision 2.14) ------------------------------------------------------------
    if (path === "/api/analytics") {
      if (s.analytics === "503") return error(503);
      return send(200, { ...f.analytics[s.analytics], metadata: { ...(f.analytics[s.analytics].metadata as Json), generated_at: new Date().toISOString() } });
    }
    if (path === "/api/backtests") {
      if (req.method === "POST") return send(202, (f.backtestDetails[0] as Json).backtest); // queued
      return send(200, { ...f.backtests, metadata: metadata() });
    }
    const runMatch = path.match(/^\/api\/backtests\/([^/]+)$/);
    if (runMatch) {
      const found = f.backtestDetails.find((d) => (d.backtest as Json).id === decodeURIComponent(runMatch[1]));
      return found ? send(200, found) : error(404);
    }
    // The dataset LIST is any provisioned analyst's (revision 2.14, row 4); everything else about a
    // dataset is privileged (UC12), and the API answers 403 to anyone else.
    if (path === "/api/eval-datasets" && req.method === "GET") return send(200, { ...f.datasets, metadata: metadata() });
    if (path.startsWith("/api/eval-datasets") && s.me !== "privileged") return error(403);
    if (path === "/api/eval-datasets") {
      if (req.method === "POST") return send(201, (f.datasetDetails[0] as Json).dataset); // a draft
      return send(200, { ...f.datasets, metadata: metadata() });
    }
    const freezeMatch = path.match(/^\/api\/eval-datasets\/([^/]+)\/freeze$/);
    if (freezeMatch) return send(200, (f.datasetDetails[1] as Json).dataset); // now frozen
    const datasetMatch = path.match(/^\/api\/eval-datasets\/([^/]+)$/);
    if (datasetMatch) {
      const found = f.datasetDetails.find((d) => (d.dataset as Json).id === decodeURIComponent(datasetMatch[1]));
      return found ? send(200, found) : error(404);
    }

    // Everything else (exports, config, prefs) is contract-only and answers 501 from the real API
    // too (routers/contract_only.py).
    return error(501);
  };
}

// --- helpers ----------------------------------------------------------------------------------------

interface Fixtures {
  page: Json;
  explanations: Json;
  details: Json[];
}

function stripDetail(d: Json): Json {
  const { metadata: _m, attribution: _a, ...summary } = d;
  return summary;
}

function allSummaries(f: Fixtures): Json[] {
  return [
    ...(f.explanations.items as Json[]),
    ...f.details.map(stripDetail),
    ...(f.page.items as Json[]),
  ];
}

function feedItems(kind: Scenario["feed"], f: Fixtures): Json[] {
  let items: Json[];
  if (kind === "empty") items = [];
  else if (kind === "explanations") items = f.explanations.items as Json[];
  else if (kind === "all-states") {
    const seen = new Set<unknown>();
    items = allSummaries(f).filter((d) => (seen.has(d.id) ? false : (seen.add(d.id), true)));
  } else items = f.page.items as Json[];
  // Live only (BR-08), newest first with the id as tie-breaker, as the readers order the feed.
  return items
    .filter((d) => d.mode === "live")
    .sort((a, b) => String(b.observed_at).localeCompare(String(a.observed_at)) || String(b.id).localeCompare(String(a.id)));
}

function matches(d: Json, q: URLSearchParams): boolean {
  const event = q.get("event");
  const market = q.get("market");
  const from = q.get("from");
  const to = q.get("to");
  if (event && String(d.event).toLowerCase() !== event.toLowerCase()) return false;
  if (market && market.toLowerCase() !== NOMINAL_MARKET) return false;
  const at = Date.parse(String(d.observed_at));
  if (from && at < Date.parse(from)) return false;
  if (to && at > Date.parse(to)) return false;
  return true;
}

function filterScope(q: URLSearchParams): string {
  return ["event", "market", "from", "to"].map((k) => `${k}=${q.get(k) ?? ""}`).join("&");
}

function encodeCursor(scope: string, offset: number): string {
  return Buffer.from(JSON.stringify({ scope, offset })).toString("base64url");
}

function decodeCursor(cursor: string): { scope: string; offset: number } | null {
  try {
    const value = JSON.parse(Buffer.from(cursor, "base64url").toString("utf8"));
    return typeof value.scope === "string" && Number.isInteger(value.offset) ? value : null;
  } catch {
    return null;
  }
}

function readCookie(header: string | undefined, name: string): string | null {
  for (const part of (header ?? "").split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return decodeURIComponent(v.join("="));
  }
  return null;
}

export function parseScenario(raw: string): Scenario {
  try {
    return { ...DEFAULT_SCENARIO, ...(JSON.parse(raw) as Partial<Scenario>) };
  } catch {
    return DEFAULT_SCENARIO;
  }
}

// The dropped-feed example from views/health-and-sessions.test.tsx (Wave 3 R-2).
const DROPPED_FEED = [
  {
    venue: "kalshi",
    state: "down",
    last_success_at: "2026-10-12T09:00:05.000000Z",
    rejection_rate: null,
    recent_events: [
      { at: "2026-10-12T09:02:30.000000Z", event: "degraded → down (elapsed_time)" },
      { at: "2026-10-12T09:01:20.000000Z", event: "up → degraded (elapsed_time)" },
    ],
  },
  {
    venue: "polymarket",
    state: "up",
    last_success_at: "2026-10-12T09:02:41.000000Z",
    rejection_rate: 0,
    recent_events: [{ at: "2026-10-12T08:55:00.000000Z", event: "unknown → up (session_started)" }],
  },
];
