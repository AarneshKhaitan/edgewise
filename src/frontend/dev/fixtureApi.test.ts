/**
 * This file tests Vite dev-server middleware: Node request and response objects, Node's filesystem,
 * and no DOM at all. It therefore runs in the node environment rather than the suite's default
 * happy-dom -- under happy-dom `import.meta.url` is an http: URL served by vitest, and resolving the
 * fixtures directory from it throws "The URL must be of scheme file" before a test can run.
 *
 * @vitest-environment node
 */
import type { IncomingMessage, ServerResponse } from "node:http";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { SCENARIO_COOKIE, createFixtureApi } from "./fixtureApi";

// The development fixture API must answer in the contract's shapes and keep the backend fixture
// readers' rules, or reviewing the UI against it would be reviewing against something else.
const api = createFixtureApi(fileURLToPath(new URL("../../../docs/api/fixtures", import.meta.url)));

async function get(path: string, scenario: Record<string, string> = {}, method = "GET") {
  let status = 0;
  let body = "";
  let passedOn = false;
  const req = {
    url: path,
    method,
    headers: { cookie: `${SCENARIO_COOKIE}=${encodeURIComponent(JSON.stringify(scenario))}` },
    socket: { destroy: () => undefined },
  } as unknown as IncomingMessage;
  const res = { statusCode: 200, setHeader: () => undefined, end: (_chunk: string) => undefined };
  res.end = (chunk: string) => {
    status = res.statusCode;
    body = chunk;
    return undefined;
  };
  await api(req, res as unknown as ServerResponse, () => {
    passedOn = true;
  });
  return { status, json: body ? JSON.parse(body) : null, passedOn };
}

describe("development fixture API", () => {
  it("leaves everything but /api, /health and /ready to Vite", async () => {
    expect((await get("/src/main.tsx")).passedOn).toBe(true);
    expect((await get("/feed-health")).passedOn).toBe(true); // a dashboard route, not the API
  });

  it("serves every explanation state by default, newest first, live only", async () => {
    const { status, json } = await get("/api/discrepancies");
    expect(status).toBe(200);
    const states = new Set(json.items.map((i: { explanation_state: string }) => i.explanation_state));
    expect(states).toEqual(new Set(["not_requested", "queued", "running", "done", "failed", "deferred"]));
    expect(json.items.every((i: { mode: string }) => i.mode === "live")).toBe(true);
    expect(json.items.every((i: { attribution?: unknown }) => !("attribution" in i))).toBe(true); // summaries
  });

  it("rejects unknown filters and oversized limits as the API does", async () => {
    expect((await get("/api/discrepancies?sport=x")).json.error.code).toBe("unknown_filter");
    expect((await get("/api/discrepancies?limit=201")).json.error.code).toBe("limit_too_large");
  });

  it("binds a cursor to the filters that produced it", async () => {
    const first = await get("/api/discrepancies", { feed: "page" });
    const cursor = first.json.next_cursor as string;
    expect(cursor).toBeTruthy();
    expect((await get(`/api/discrepancies?cursor=${cursor}`, { feed: "page" })).status).toBe(200);
    const moved = await get(`/api/discrepancies?cursor=${cursor}&event=Other`, { feed: "page" });
    expect(moved.status).toBe(422);
    expect(moved.json.error.code).toBe("invalid_cursor");
  });

  it("gives a report a result exactly when its job is done (B19)", async () => {
    expect((await get("/api/discrepancies/d-2001")).json.attribution.classification).toBe("information_driven");
    const queued = (await get("/api/discrepancies/d-2101")).json;
    expect(queued.explanation_state).toBe("queued");
    expect(queued.attribution).toBeNull();
    expect((await get("/api/discrepancies/nope")).status).toBe(404);
  });

  it("denies a pending analyst everything but /api/me", async () => {
    expect((await get("/api/me", { me: "pending" })).json.state).toBe("pending");
    expect((await get("/api/discrepancies", { me: "pending" })).status).toBe(403);
  });

  it("answers 501 for the contract-only routes, as routers/contract_only.py does", async () => {
    expect((await get("/api/config")).json.error.code).toBe("not_implemented");
    expect((await get("/api/export")).status).toBe(501);
  });

  it("serves the evaluation views from their fixtures (revision 2.14)", async () => {
    const analytics = await get("/api/analytics");
    expect(analytics.status).toBe(200);
    expect(Object.keys(analytics.json.figures)).toContain("model_unresolved");
    expect((await get("/api/analytics", { analytics: "unavailable" })).json.figures.coverage.state).toBe("unavailable");
    expect((await get("/api/backtests")).json.items.length).toBeGreaterThan(0);
    expect((await get("/api/backtests/12")).json.backtest.state).toBe("completed");
    expect((await get("/api/backtests/999")).status).toBe(404);
  });

  it("lists datasets for any analyst but keeps their cases and writes for administrators", async () => {
    expect((await get("/api/eval-datasets", { me: "analyst" })).status).toBe(200);
    expect((await get("/api/eval-datasets/ds-2", { me: "analyst" })).status).toBe(403);
    expect((await get("/api/eval-datasets", { me: "analyst" }, "POST")).status).toBe(403);
    expect((await get("/api/eval-datasets/ds-2", { me: "privileged" })).json.dataset.state).toBe("frozen");
  });

  it("accepts exactly the dashboard's three writes and refuses every other one", async () => {
    expect((await get("/api/backtests", {}, "POST")).status).toBe(202);
    expect((await get("/api/eval-datasets", { me: "privileged" }, "POST")).status).toBe(201);
    expect((await get("/api/eval-datasets/ds-1/freeze", { me: "privileged" }, "POST")).status).toBe(200);
    expect((await get("/api/discrepancies", {}, "POST")).status).toBe(501);
    expect((await get("/api/config", {}, "PUT")).status).toBe(501);
  });

  it("reports a venue with no data as unknown (BR-05)", async () => {
    const venues = (await get("/api/feeds/health")).json.venues as { venue: string; state: string }[];
    expect(venues.find((v) => v.venue === "venue-c")?.state).toBe("unknown");
  });

  it("keeps /ready's 503 body as data", async () => {
    const r = await get("/ready", { ready: "unavailable" });
    expect(r.status).toBe(503);
    expect(r.json.status).toBe("unavailable");
  });
});
