import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import feedEmpty from "@fixtures/discrepancies.empty.json";
import feedPage from "@fixtures/discrepancies.page.json";
import type { DiscrepancyPage } from "../api/types";
import { fail, mockApi, ok, renderAt } from "../test/harness";

const page = feedPage as DiscrepancyPage;

describe("feed (UC1)", () => {
  it("renders every discrepancy with its explanation state, each distinct (D-2)", async () => {
    mockApi({ "/api/discrepancies": ok({ ...page, next_cursor: null }) });
    renderAt("/");
    const rows = await screen.findAllByTestId("discrepancy");
    expect(rows).toHaveLength(6);

    const kinds = rows.map((r) => r.querySelector("[data-kind]")!.getAttribute("data-kind"));
    // Five job states and both classifications: six distinct presentations, one per item.
    expect(new Set(kinds)).toEqual(
      new Set(["queued", "running", "supported", "unresolved", "deferred", "failed"]),
    );
  });

  it("does not present unresolved as an error (D-2)", async () => {
    mockApi({ "/api/discrepancies": ok({ ...page, next_cursor: null }) });
    renderAt("/");
    await screen.findAllByTestId("discrepancy");
    const unresolved = document.querySelector('[data-kind="unresolved"]')!;
    const failed = document.querySelector('[data-kind="failed"]')!;
    const deferred = document.querySelector('[data-kind="deferred"]')!;
    expect(unresolved.getAttribute("data-tone")).toBe("result");
    expect(failed.getAttribute("data-tone")).toBe("error");
    expect(deferred.getAttribute("data-tone")).toBe("notice"); // operational, and not "unresolved"
    expect(unresolved.textContent).not.toMatch(/fail|error/i);
    expect(deferred.textContent).not.toMatch(/unresolved/i);
  });

  it("shows in-flight explanations as themselves immediately", async () => {
    mockApi({ "/api/discrepancies": ok({ ...page, next_cursor: null }) });
    renderAt("/");
    await screen.findAllByTestId("discrepancy");
    expect(screen.getByText("Explanation queued")).toBeInTheDocument();
    expect(screen.getByText("Explanation in progress")).toBeInTheDocument();
  });

  it("links each row to its report", async () => {
    mockApi({ "/api/discrepancies": ok({ ...page, next_cursor: null }) });
    renderAt("/");
    const first = (await screen.findAllByTestId("discrepancy"))[0];
    expect(within(first).getByRole("link")).toHaveAttribute("href", "/d/d-1006");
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
    expect(empty).toHaveTextContent("No live discrepancies right now");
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
    await waitFor(() => expect(screen.getAllByTestId("discrepancy")).toHaveLength(7));
    expect(calls.at(-1)!.searchParams.get("cursor")).toBe(page.next_cursor);
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull(); // no further page
  });
});
