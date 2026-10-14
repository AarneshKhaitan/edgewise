import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import feedEmpty from "@fixtures/discrepancies.empty.json";
import feedPage from "@fixtures/discrepancies.page.json";
import explanationsPage from "@fixtures/discrepancies.explanations.page.json";
import detail from "@fixtures/discrepancy.detail.json";
import sessionsList from "@fixtures/sessions.list.json";
import sessionSealed from "@fixtures/sessions.sealed.json";
import sessionFailed from "@fixtures/sessions.failed.json";
import feeds from "@fixtures/feeds.health.json";
import type { DiscrepancyDetail, DiscrepancyPage } from "../api/types";
import { fail, mockApi, ok, renderAt, unprocessable } from "../test/harness";

const page = feedPage as DiscrepancyPage;
const inFlight = explanationsPage as DiscrepancyPage;

/** The report for one of the in-flight list items: the summary plus a null attribution (B19). */
function reportFor(index: number): DiscrepancyDetail {
  return { ...(detail as DiscrepancyDetail), ...inFlight.items[index], attribution: null };
}

describe("data kept on screen when a refresh fails (BR-08)", () => {
  it("labels the feed as possibly out of date instead of replacing it with an error", async () => {
    let healthy = true;
    mockApi({ "/api/discrepancies": () => (healthy ? ok({ ...page, next_cursor: null }) : fail(503)) });
    const { client } = renderAt("/");
    expect(await screen.findAllByTestId("discrepancy")).toHaveLength(2); // two episodes
    expect(screen.getAllByTestId("earlier-observation")).toHaveLength(4); // their earlier rows

    healthy = false;
    await act(() => client.refetchQueries({ queryKey: ["feed"] }));

    const stale = await screen.findByTestId("stale");
    expect(stale).toHaveTextContent("Showing data from");
    expect(stale).toHaveTextContent("may no longer be current");
    expect(screen.getAllByTestId("discrepancy")).toHaveLength(2); // still there
    expect(screen.getAllByTestId("earlier-observation")).toHaveLength(4);
  });
});

describe("feed: the 422 codes are told apart (Record 2.1)", () => {
  it("offers to reload from the newest when the next page's cursor is rejected", async () => {
    const { calls } = mockApi({
      "/api/discrepancies": (url) => (url.searchParams.has("cursor") ? unprocessable("invalid_cursor") : ok(page)),
    });
    renderAt("/");
    await screen.findAllByTestId("discrepancy");
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveAttribute("data-code", "invalid_cursor");
    expect(alert).toHaveTextContent("The list changed since it was loaded");
    expect(screen.getAllByTestId("discrepancy")).toHaveLength(2); // the loaded page stays
    expect(screen.getAllByTestId("earlier-observation")).toHaveLength(4);
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull(); // no retry with the bad cursor

    fireEvent.click(within(alert).getByRole("button", { name: "Reload from the newest" }));
    await waitFor(() => expect(calls.at(-1)!.searchParams.has("cursor")).toBe(false));
  });

  it("names an unsupported filter and shows the server's reason", async () => {
    mockApi({ "/api/discrepancies": unprocessable("unknown_filter") });
    renderAt("/");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("That filter is not supported");
    expect(alert).toHaveTextContent("Unknown filter: sport.");
    expect(within(alert).queryByRole("button")).toBeNull(); // a 4xx is an answer, not a glitch
  });

  it("offers a retry for a 503, and retrying asks again", async () => {
    let calls = 0;
    mockApi({
      "/api/discrepancies": () => {
        calls += 1;
        return calls === 1 ? fail(503) : ok(feedEmpty);
      },
    });
    renderAt("/");
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByTestId("empty")).toHaveTextContent("No live discrepancies right now");
  });
});

describe("feed filters", () => {
  it("sends from and to as UTC timestamps", async () => {
    const { calls } = mockApi({ "/api/discrepancies": ok(feedEmpty) });
    renderAt("/");
    await screen.findByTestId("empty");
    fireEvent.change(screen.getByLabelText("From (UTC)"), { target: { value: "2026-10-08T14:00" } });
    fireEvent.change(screen.getByLabelText("To (UTC)"), { target: { value: "2026-10-08T15:30" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => expect(calls.at(-1)!.searchParams.get("from")).toBe("2026-10-08T14:00:00Z"));
    expect(calls.at(-1)!.searchParams.get("to")).toBe("2026-10-08T15:30:00Z");
  });

  it("says when filters, not the feed, are why nothing shows", async () => {
    mockApi({ "/api/discrepancies": ok(feedEmpty) });
    renderAt("/?event=Nothing%20Here");
    const empty = await screen.findByTestId("empty");
    expect(empty).toHaveTextContent("No live discrepancies match these filters");
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await screen.findByTestId("empty")).toHaveTextContent("No live discrepancies right now");
  });

  it("counts the explanation states on screen without calling any of them a result", async () => {
    mockApi({ "/api/discrepancies": ok({ ...inFlight, next_cursor: null }) });
    renderAt("/");
    const tally = await screen.findByRole("list", { name: "Explanation states on screen" });
    expect(tally).toHaveTextContent("1 queued");
    expect(tally).toHaveTextContent("1 running");
    expect(tally).toHaveTextContent("1 failed");
  });
});

describe("report: every explanation state has its own panel (D-2, OUT-05)", () => {
  it("says a queued job is being waited on, and that the page keeps checking", async () => {
    mockApi({ "/api/discrepancies/d-2101": ok(reportFor(0)) });
    renderAt("/d/d-2101");
    const panel = await screen.findByTestId("explanation-state");
    expect(panel).toHaveAttribute("data-kind", "queued");
    expect(panel).toHaveTextContent("Explanation queued");
    expect(panel).toHaveTextContent("checks again every 5 s");
    expect(screen.queryByTestId("classification")).toBeNull();
  });

  it("says a running job is in progress", async () => {
    mockApi({ "/api/discrepancies/d-2102": ok(reportFor(1)) });
    renderAt("/d/d-2102");
    expect(await screen.findByTestId("explanation-state")).toHaveTextContent("Explanation in progress");
  });

  it("presents a failure as operational, with no result", async () => {
    mockApi({ "/api/discrepancies/d-2103": ok(reportFor(2)) });
    renderAt("/d/d-2103");
    const panel = await screen.findByTestId("explanation-state");
    expect(panel).toHaveTextContent("Explanation failed — no result was recorded");
    expect(panel).toHaveTextContent("says nothing about the cause of the gap");
    expect(screen.queryByRole("region", { name: "Explanation" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull(); // a failed job is a state of the report, not a page error
  });

  it("explains not_requested as no job, not as an empty result", async () => {
    mockApi({ "/api/discrepancies/d-1006": ok(detail) });
    renderAt("/d/d-1006");
    expect(await screen.findByTestId("explanation-state")).toHaveTextContent("No explanation job exists");
  });

  it("shows the configuration version and no row for versions no route records", async () => {
    mockApi({ "/api/discrepancies/d-1006": ok(detail) });
    renderAt("/d/d-1006");
    await screen.findByTestId("explanation-state");
    const value = (term: string) => screen.getByText(term, { selector: "dt" }).nextElementSibling!.textContent;
    expect(value("Configuration")).toBe("cfg-1");
    for (const absent of ["Detector", "Derivation", "Identity"]) {
      expect(screen.queryByText(absent, { selector: "dt" })).toBeNull();
    }
  });

  it("draws the divergence on the probability scale with the same numbers as the table", async () => {
    mockApi({ "/api/discrepancies/d-1006": ok(detail) });
    renderAt("/d/d-1006");
    const ruler = await screen.findByRole("img", { name: /venue-b 55\.0%, venue-a 62\.0%; gap 7\.0 pts/ });
    expect(ruler).toBeInTheDocument();
  });
});

describe("labels that keep the screen honest", () => {
  it("states that feed health comes from a fixture while it does", async () => {
    mockApi({ "/api/feeds/health": ok(feeds) });
    renderAt("/feed-health");
    expect(await screen.findByTestId("health-source")).toHaveTextContent("come from a published fixture");
  });

  it("keeps the experimental-screening note visible on every page", async () => {
    mockApi({ "/api/sessions": ok({ ...sessionsList, items: [], next_cursor: null }) });
    renderAt("/sessions");
    await screen.findByTestId("empty");
    expect(screen.getByText(/Flags are provisional/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing here is a recommendation to act on a price/)).toBeInTheDocument();
  });

  it("gives a 501 a local-development hint about the auth mode", async () => {
    mockApi({ "/api/me": fail(501) });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("EDGEWISE_AUTH_MODE=disabled");
  });
});

describe("session lifecycle", () => {
  it("marks a sealed session's position on the one-way lifecycle", async () => {
    mockApi({ "/api/sessions/3": ok(sessionSealed) });
    renderAt("/sessions/3");
    const steps = within(await screen.findByRole("list", { name: "Session lifecycle" })).getAllByRole("listitem");
    expect(steps.map((s) => s.textContent)).toEqual(["Planned", "Active", "Closing", "Draining", "Sealed"]);
    expect(steps[4]).toHaveAttribute("aria-current", "step");
  });

  it("shows a failed session leaving the lifecycle, never as sealed", async () => {
    mockApi({ "/api/sessions/2": ok(sessionFailed) });
    renderAt("/sessions/2");
    const list = await screen.findByRole("list", { name: "Session lifecycle" });
    const current = list.querySelector('[aria-current="step"]');
    expect(current).toHaveTextContent("Failed");
  });
});
