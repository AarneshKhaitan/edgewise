import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import feedEmpty from "@fixtures/discrepancies.empty.json";
import feedPage from "@fixtures/discrepancies.page.json";
import explanationsPage from "@fixtures/discrepancies.explanations.page.json";
import type { DiscrepancyPage } from "../api/types";
import { fail, mockApi, ok, renderAt } from "../test/harness";

const page = feedPage as DiscrepancyPage;

/** Every observation on screen: each episode's latest in full, the rest in its earlier table. */
const observationCount = () =>
  screen.queryAllByTestId("discrepancy").length + screen.queryAllByTestId("earlier-observation").length;

describe("feed (UC1)", () => {
  it("renders every discrepancy with experimental screening and no explanation job", async () => {
    mockApi({ "/api/discrepancies": ok({ ...page, next_cursor: null }) });
    renderAt("/");
    const rows = await screen.findAllByTestId("discrepancy");
    expect(rows).toHaveLength(2); // one full card per episode: its latest observation
    expect(observationCount()).toBe(6); // and every observation still on screen

    expect(rows.every((r) => r.querySelector('[data-kind="not_requested"]'))).toBe(true);
    expect(rows[0]).toHaveTextContent("Experimental screening");
    expect(rows[0]).toHaveTextContent("Threshold: synthetic-wave2-v1");
    expect(rows[0]).toHaveTextContent("Explanation not requested");
  });

  it("names each explanation state without presenting it as a result (B19, OUT-05)", async () => {
    mockApi({
      "/api/discrepancies": ok({ ...(explanationsPage as DiscrepancyPage), next_cursor: null }),
    });
    renderAt("/");
    const rows = await screen.findAllByTestId("discrepancy");
    expect(rows.map((r) => r.querySelector("[data-kind]")?.getAttribute("data-kind"))).toEqual([
      "queued",
      "running",
      "failed",
    ]);
    expect(rows[0]).toHaveTextContent("Explanation queued");
    expect(rows[1]).toHaveTextContent("Explanation in progress");
    expect(rows[2]).toHaveTextContent("Explanation failed — no result was recorded");
  });

  it("links each row to its report", async () => {
    mockApi({ "/api/discrepancies": ok({ ...page, next_cursor: null }) });
    renderAt("/");
    const first = (await screen.findAllByTestId("discrepancy"))[0];
    expect(within(first).getByRole("link", { name: "d-1006" })).toHaveAttribute("href", "/d/d-1006");
  });

  it("labels demonstration data on screen (D-5)", async () => {
    mockApi({ "/api/discrepancies": ok(feedEmpty) });
    renderAt("/");
    expect(await screen.findByTestId("demo-banner")).toHaveTextContent("Demonstration data");
  });

  it("renders an empty feed as a normal state, not an error (empty state)", async () => {
    mockApi({ "/api/discrepancies": ok(feedEmpty) });
    renderAt("/");
    const empty = await screen.findByTestId("empty");
    expect(empty).toHaveTextContent("No discrepancies right now");
    expect(empty).toHaveTextContent("does not mean the venues agree");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows a loading state first", () => {
    mockApi({ "/api/discrepancies": ok(feedEmpty) });
    renderAt("/");
    expect(screen.getByRole("status")).toHaveTextContent(/Loading/);
  });

  it("renders a failing API as an error state (failure)", async () => {
    mockApi({ "/api/discrepancies": fail(503) });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("A service is unavailable");
  });

  it("renders 403 on the feed as an access state", async () => {
    mockApi({ "/api/discrepancies": fail(403) });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("You do not have access");
  });

  it("passes the filters to the API and ignores empty ones", async () => {
    const { calls } = mockApi({ "/api/discrepancies": ok(feedEmpty) });
    renderAt("/");
    await screen.findByTestId("empty");
    fireEvent.change(screen.getByLabelText("Event"), { target: { value: "Synthetic FC v Example United" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await screen.findByTestId("empty");
    const last = calls.filter((c) => c.pathname === "/api/discrepancies").at(-1)!;
    expect(last.searchParams.get("event")).toBe("Synthetic FC v Example United");
    expect(last.searchParams.has("market")).toBe(false);
  });

  it("loads the next page with the opaque cursor it was given", async () => {
    const second: DiscrepancyPage = { ...page, items: [{ ...page.items[0], id: "d-2000" }], next_cursor: null };
    const { calls } = mockApi({
      "/api/discrepancies": (url) => ok(url.searchParams.has("cursor") ? second : page),
    });
    renderAt("/");
    await screen.findAllByTestId("discrepancy");
    fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
    await waitFor(() => expect(observationCount()).toBe(7));
    expect(calls.at(-1)!.searchParams.get("cursor")).toBe(page.next_cursor);
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull(); // no further page
  });
});

describe("episode binding (B18)", () => {
  it("shows each row's episode, state, revision and live mode", async () => {
    mockApi({ "/api/discrepancies": ok({ ...page, next_cursor: null }) });
    renderAt("/");
    const rows = await screen.findAllByTestId("discrepancy");
    const open = within(rows[0]).getByTestId("episode");
    expect(open).toHaveAttribute("data-state", "open");
    expect(open).toHaveTextContent("Live");
    expect(open).toHaveTextContent("Episode e-11 open");
    expect(open).toHaveTextContent("revision 1 of 1");
    const closed = within(rows[1]).getByTestId("episode");
    expect(closed).toHaveTextContent("closed: below threshold for three comparable cycles");
    // Two discrepancies of one episode share its single revision: one card, shown once.
    expect(screen.getAllByTestId("episode-card")[0]).toHaveTextContent("Episode e-11: 2 qualifying observations");
  });

  it("never presents a replay record as live, and never calls finalization a resolution", async () => {
    const replayed = {
      ...page.items[0],
      mode: "replay" as const,
      episode_state: "closed" as const,
      episode_close_reason: "scope_finalized" as const,
    };
    mockApi({ "/api/discrepancies": ok({ ...page, items: [replayed], next_cursor: null }) });
    renderAt("/");
    const badge = within(await screen.findByTestId("discrepancy")).getByTestId("episode");
    expect(badge).toHaveTextContent("Replay — not live");
    expect(badge).not.toHaveTextContent(/^Live/);
    expect(badge).toHaveTextContent("not a resolution");
  });
});

describe("episode-level feed (Wave 3 §8.2)", () => {
  it("lists one card per episode with its qualifying observations inside", async () => {
    mockApi({ "/api/discrepancies": ok({ ...page, next_cursor: null }) });
    renderAt("/");
    const cards = await screen.findAllByTestId("episode-card");
    expect(cards).toHaveLength(2); // six observations, two episodes
    expect(cards[0]).toHaveTextContent("Episode e-11: 2 qualifying observations");
    expect(within(cards[0]).getAllByTestId("discrepancy")).toHaveLength(1); // the latest, in full
    expect(within(cards[0]).getAllByTestId("earlier-observation")).toHaveLength(1);
    expect(within(cards[1]).getAllByTestId("discrepancy")).toHaveLength(1);
    expect(within(cards[1]).getAllByTestId("earlier-observation")).toHaveLength(3);
    expect(within(cards[1]).getByTestId("earlier-observations")).toHaveTextContent("3 earlier observations");
    expect(within(cards[1]).getAllByTestId("episode")[0]).toHaveAttribute("data-state", "closed");
  });
});
