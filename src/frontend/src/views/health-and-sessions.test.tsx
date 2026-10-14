import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import feeds from "@fixtures/feeds.health.json";
import sessionsList from "@fixtures/sessions.list.json";
import sessionSealed from "@fixtures/sessions.sealed.json";
import sessionFailed from "@fixtures/sessions.failed.json";
import captureRequests from "@fixtures/capture-requests.list.json";
import type { FeedsHealth, SessionDetail, VenueHealth } from "../api/types";
import { fireEvent } from "@testing-library/react";
import { ME, fail, mockApi, ok, renderAt } from "../test/harness";

describe("feed health (UC10)", () => {
  it("between sessions shows Up or Down from the reachability check (revision 2.14 row 9)", async () => {
    const now = new Date().toISOString();
    const venue = (name: string, reachability: VenueHealth["reachability"]): VenueHealth => ({
      venue: name,
      state: "unknown",
      last_success_at: null,
      rejection_rate: null,
      reachability,
      recent_events: [],
    });
    mockApi({
      "/api/feeds/health": ok({
        ...(feeds as FeedsHealth),
        venues: [
          venue("kalshi", { reachable: true, checked_at: now, failure: null, latency_ms: 300 }),
          venue("polymarket", { reachable: false, checked_at: now, failure: "timeout", latency_ms: 5000 }),
          venue("third", null),
        ],
      }),
    });
    renderAt("/feed-health");
    const rows = await screen.findAllByTestId("venue");
    expect(rows.map((r) => r.getAttribute("data-state"))).toEqual(["up", "down", "unknown"]);
    expect(rows[0]).toHaveTextContent("Up");
    expect(within(rows[0]).getByTestId("state-detail")).toHaveTextContent("reachable");
    expect(within(rows[0]).getByTestId("state-detail")).toHaveTextContent("not capturing");
    expect(within(rows[1]).getByTestId("state-detail")).toHaveTextContent("unreachable (timed out)");
    expect(within(rows[2]).getByText("No data")).toBeInTheDocument(); // never probed: nothing to say
  });

  it("during a session shows the captured-data state, never the probe", async () => {
    mockApi({
      "/api/feeds/health": ok({
        ...(feeds as FeedsHealth),
        venues: [
          {
            venue: "kalshi",
            state: "degraded",
            last_success_at: new Date().toISOString(),
            rejection_rate: null,
            reachability: { reachable: true, checked_at: new Date().toISOString(), failure: null, latency_ms: 200 },
            recent_events: [],
          },
        ],
      }),
    });
    renderAt("/feed-health");
    const [row] = await screen.findAllByTestId("venue");
    expect(row.getAttribute("data-state")).toBe("degraded");
    expect(within(row).getByTestId("state-detail")).toHaveTextContent("from captured data");
  });

  it("shows each venue's state, and a venue with no data as no data (BR-05)", async () => {
    mockApi({ "/api/feeds/health": ok(feeds) });
    renderAt("/feed-health");
    const rows = await screen.findAllByTestId("venue");
    expect(rows.map((r) => r.getAttribute("data-state"))).toEqual(["up", "down", "unknown"]);
    const unknown = rows[2];
    expect(within(unknown).getByText("No data")).toBeInTheDocument();
    expect(unknown).not.toHaveTextContent(/\bdown\b/i);
  });

  it("never renders an unavailable figure as zero (D-3)", async () => {
    mockApi({ "/api/feeds/health": ok(feeds) });
    renderAt("/feed-health");
    const unknown = (await screen.findAllByTestId("venue"))[2];
    const cells = within(unknown).getAllByRole("cell");
    expect(cells[1]).toHaveTextContent("Unavailable"); // last success
    expect(cells[2]).toHaveTextContent("Unavailable"); // rejection rate
    expect(unknown).not.toHaveTextContent(/\b0(\.0)?%/);
  });

  it("shows a real zero as zero, because it is one", async () => {
    const data: FeedsHealth = structuredClone(feeds) as FeedsHealth;
    data.venues[0].rejection_rate = 0;
    mockApi({ "/api/feeds/health": ok(data) });
    renderAt("/feed-health");
    expect((await screen.findAllByTestId("venue"))[0]).toHaveTextContent("0.0%");
  });

  it("renders the API's own liveness alongside", async () => {
    mockApi({ "/api/feeds/health": ok(feeds) });
    renderAt("/feed-health");
    expect(await screen.findByText("All systems operational")).toBeInTheDocument();
  });

  it("renders an empty venue list as a state", async () => {
    mockApi({ "/api/feeds/health": ok({ ...feeds, venues: [] }) });
    renderAt("/feed-health");
    expect(await screen.findByTestId("empty")).toHaveTextContent("No venues are configured yet");
  });

  it("renders a failing dependency as an error state", async () => {
    mockApi({ "/api/feeds/health": fail(503) });
    renderAt("/feed-health");
    expect(await screen.findByRole("alert")).toHaveTextContent("A service is unavailable");
  });
});

describe("sessions", () => {
  it("lists sessions with their state and outcome", async () => {
    mockApi({ "/api/sessions": ok(sessionsList) });
    renderAt("/sessions");
    const rows = await screen.findAllByTestId("session");
    expect(rows.map((r) => r.getAttribute("data-state"))).toEqual(["sealed", "planned", "sealed", "failed"]);
    expect(rows[2]).toHaveTextContent("Sealed, drain complete");
    expect(rows[3]).toHaveTextContent("Failed: payload store unwritable during drain");
    expect(within(rows[1]).getByRole("link")).toHaveAttribute("href", "/sessions/4");
    // revision 2.14 row 6: the demo session is labelled; live ones carry no tag
    expect(within(rows[0]).getByTestId("origin-demo")).toHaveTextContent("Demo");
    expect(rows.slice(1).every((r) => within(r).queryByTestId("origin-demo") === null)).toBe(true);
  });

  it("renders no sessions as an empty state", async () => {
    mockApi({ "/api/sessions": ok({ ...sessionsList, items: [], next_cursor: null }) });
    renderAt("/sessions");
    expect(await screen.findByTestId("empty")).toHaveTextContent("No sessions have been planned yet");
  });

  it("renders a failing API as an error state", async () => {
    mockApi({ "/api/sessions": fail(503) });
    renderAt("/sessions");
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("shows a sealed session's counts, including no_result_at_seal of zero", async () => {
    mockApi({ "/api/sessions/3": ok(sessionSealed) });
    renderAt("/sessions/3");
    expect(await screen.findByTestId("no-result-at-seal")).toHaveTextContent("0"); // a real zero
    const value = (term: string) => screen.getByText(term, { selector: "dt" }).nextElementSibling!.textContent;
    expect(value("Requests attempted")).toBe("1800");
    expect(value("Failed results")).toBe("36"); // a provider matter, reported apart from no-result
  });

  it("shows no_result_at_seal as unavailable for a session that has not sealed (D-3)", async () => {
    mockApi({ "/api/sessions/2": ok(sessionFailed) });
    renderAt("/sessions/2");
    const value = await screen.findByTestId("no-result-at-seal");
    expect(value).toHaveTextContent("Unavailable until sealed");
    expect(value).not.toHaveTextContent(/^0$/);
  });

  it("renders a missing session as not found", async () => {
    mockApi({ "/api/sessions/999": fail(404) });
    renderAt("/sessions/999");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });

  it("keeps the type of a session detail honest", () => {
    const detail = sessionSealed as SessionDetail;
    expect(detail.counts.no_result_at_seal).toBe(0);
  });
});

describe("demonstration label scope (BR-08)", () => {
  it("keeps the label on fixture-backed feed health even when live data is enabled", async () => {
    const { showsDemoBanner } = await import("../Layout");
    expect(showsDemoBanner("/feed-health", false)).toBe(true);
    expect(showsDemoBanner("/", false)).toBe(false);
    expect(showsDemoBanner("/sessions/2", false)).toBe(false);
    expect(showsDemoBanner("/sessions", true)).toBe(true);
    // With the Postgres health reader the health page is live data too.
    expect(showsDemoBanner("/feed-health", false, false)).toBe(false);
  });
});

describe("persisted feed health (Wave 3 H-14, R-2)", () => {
  it("states the rejection rate's market-level meaning", async () => {
    mockApi({ "/api/feeds/health": ok(feeds) });
    renderAt("/feed-health");
    const note = await screen.findByTestId("rejection-rate-meaning");
    expect(note).toHaveTextContent("market-level");
    expect(note).toHaveTextContent("not a per-quote");
    expect(note).toHaveTextContent("never as 0%");
  });

  it("shows a dropped feed as down with the transition history", async () => {
    const data: FeedsHealth = {
      ...(feeds as FeedsHealth),
      venues: [
        {
          venue: "kalshi",
          state: "down",
          last_success_at: "2026-10-12T09:00:05.000000Z",
          rejection_rate: null,
          reachability: null,
          recent_events: [
            { at: "2026-10-12T09:02:30.000000Z", event: "degraded → down (elapsed_time)" },
            { at: "2026-10-12T09:01:20.000000Z", event: "up → degraded (elapsed_time)" },
          ],
        },
      ],
    };
    mockApi({ "/api/feeds/health": ok(data) });
    renderAt("/feed-health");
    const row = await screen.findByTestId("venue");
    expect(row).toHaveAttribute("data-state", "down");
    expect(row).toHaveTextContent("Down");
    expect(row).toHaveTextContent("degraded → down (elapsed_time)");
    expect(row).toHaveTextContent("Unavailable");
  });
});

describe("capture sessions from the dashboard (revision 2.14 row 5)", () => {
  const queue = (items: unknown[]) => ok({ items });

  it("lets an administrator request a bounded demo session, and sends only the request", async () => {
    const { requests } = mockApi({
      "/api/me": ok(ME.privileged),
      "/api/sessions": ok(sessionsList),
      "/api/capture-requests": (_url, init) =>
        init?.method === "POST" ? { status: 202, body: captureRequests.items[0] } : queue([]),
    });
    renderAt("/sessions");
    const form = await screen.findByRole("form", { name: "Start a capture session" });
    fireEvent.click(within(form).getByRole("radio", { name: /Demo/ }));
    fireEvent.change(within(form).getByRole("combobox", { name: "Length" }), { target: { value: "1" } });
    fireEvent.click(within(form).getByRole("button", { name: "Start session" }));
    await screen.findAllByTestId("session");
    await vi.waitFor(() => {
      const posted = requests.filter((r) => r.method === "POST");
      expect(posted.map((r) => [r.url.pathname, r.body])).toEqual([
        ["/api/capture-requests", { origin: "demo", minutes: 1 }],
      ]);
    });
  });

  it("offers no start form to an analyst, who still sees the queue", async () => {
    mockApi({ "/api/sessions": ok(sessionsList), "/api/capture-requests": ok(captureRequests) });
    renderAt("/sessions");
    expect(await screen.findAllByTestId("capture-request")).toHaveLength(4);
    expect(screen.queryByRole("form", { name: "Start a capture session" })).toBeNull();
  });

  it("disables the button while a session is open and says why", async () => {
    mockApi({
      "/api/me": ok(ME.privileged),
      "/api/sessions": ok(sessionsList),
      "/api/capture-requests": ok(captureRequests),
    });
    renderAt("/sessions");
    await screen.findAllByTestId("capture-request");
    expect(screen.getByRole("button", { name: "Start session" })).toBeDisabled();
    expect(screen.getByText(/already requested or running/)).toBeInTheDocument();
  });

  it("shows each request's state, its session, a failure's fixed reason and a stale-queue note", async () => {
    mockApi({ "/api/sessions": ok(sessionsList), "/api/capture-requests": ok(captureRequests) });
    renderAt("/sessions");
    const rows = await screen.findAllByTestId("capture-request");
    expect(rows.map((r) => r.getAttribute("data-state"))).toEqual(["requested", "failed", "done", "running"]);
    expect(rows[1]).toHaveTextContent("Live capture is not enabled on the capture worker.");
    expect(within(rows[2]).getByRole("link", { name: "Session #6" })).toHaveAttribute("href", "/sessions/6");
    expect(within(rows[2]).getByRole("link", { name: "See its episodes in the feed" })).toHaveAttribute("href", "/");
    expect(within(rows[0]).getByTestId("origin-demo")).toBeInTheDocument();
    // the fixture's request is from 2026, long before the test runs: nothing has picked it up
    expect(within(rows[0]).getByTestId("no-capture-worker")).toBeInTheDocument();
  });

  it("labels a demo session's own page", async () => {
    const demo = sessionsList.items[0];
    mockApi({ "/api/sessions/5": ok({ ...sessionSealed, session: demo }) });
    renderAt("/sessions/5");
    expect(await screen.findByTestId("demo-note")).toHaveTextContent("This is not a live capture");
  });
});
