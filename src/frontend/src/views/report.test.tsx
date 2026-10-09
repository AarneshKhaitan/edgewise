import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import supported from "@fixtures/discrepancy.supported.json";
import unresolved from "@fixtures/discrepancy.unresolved.json";
import inFlight from "@fixtures/discrepancy.in_flight.json";
import deferred from "@fixtures/discrepancy.deferred.json";
import failed from "@fixtures/discrepancy.failed.json";
import { fail, mockApi, ok, renderAt } from "../test/harness";

const at = (id: string) => `/api/discrepancies/${id}`;

describe("report (UC2)", () => {
  it("renders prices, divergence and a supported attribution with source-linked evidence", async () => {
    mockApi({ [at("d-1006")]: ok(supported) });
    renderAt("/d/d-1006");

    const prices = await screen.findByRole("table", { name: "Compared prices" });
    expect(within(prices).getByText("venue-a")).toBeInTheDocument();
    expect(within(prices).getByText("62.0%")).toBeInTheDocument();
    expect(screen.getByText("Divergence: 7.0 pts")).toBeInTheDocument();

    expect(screen.getAllByText("team news", { selector: "strong" })).toHaveLength(2); // attribution + candidate
    expect(screen.getByText(/confidence 74%/)).toBeInTheDocument();
    const candidates = screen.getByRole("list", { name: "Candidate causes" });
    expect(within(candidates).getAllByRole("listitem")).toHaveLength(3);
    expect(within(candidates).getByText(/\(selected\)/)).toBeInTheDocument();
    expect(screen.getByText(/Limitations:/)).toBeInTheDocument();

    const evidence = screen.getByRole("list", { name: "Evidence" });
    const source = within(evidence).getByRole("link", { name: "source" });
    expect(source).toHaveAttribute("href", "https://example.invalid/lineup");
    expect(source).toHaveAttribute("rel", "noopener noreferrer");
    expect(evidence).toHaveTextContent("first observed"); // availability, not just publication
  });

  it("renders unresolved as a result, with no attribution and no error styling", async () => {
    mockApi({ [at("d-1001")]: ok(unresolved) });
    renderAt("/d/d-1001");
    expect(await screen.findByText(/The analysis completed/)).toHaveTextContent("a result, not a fault");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/Candidate causes/)).toBeNull();
  });

  it.each([
    ["queued", "d-1003", { ...inFlight, explanation_state: "queued" }, /waiting to start/],
    ["running", "d-1002", inFlight, /being produced/],
    ["deferred", "d-1004", deferred, /operational pause, not a finding/],
    ["failed", "d-1005", failed, /could not be produced/],
  ])("renders an explanation that is %s as itself, not as an empty report", async (_, id, body, text) => {
    mockApi({ [at(id)]: ok(body) });
    renderAt(`/d/${id}`);
    expect(await screen.findByText(text)).toBeInTheDocument();
    // The prices are still there: a report never looks empty while an explanation is in flight.
    expect(screen.getByRole("table", { name: "Compared prices" })).toBeInTheDocument();
  });

  it("distinguishes deferred from unresolved", async () => {
    mockApi({ [at("d-1004")]: ok(deferred) });
    renderAt("/d/d-1004");
    await screen.findByText(/operational pause/);
    expect(document.querySelector("[data-kind]")!.getAttribute("data-kind")).toBe("deferred");
    expect(screen.queryByText(/unresolved/i)).toBeNull();
  });

  it("renders not found as a state with a way back", async () => {
    mockApi({ [at("nope")]: fail(404) });
    renderAt("/d/nope");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
    expect(screen.getByRole("link", { name: "← Feed" })).toHaveAttribute("href", "/");
  });

  it("renders 403 as an access state", async () => {
    mockApi({ [at("d-1006")]: fail(403) });
    renderAt("/d/d-1006");
    expect(await screen.findByRole("alert")).toHaveTextContent("You do not have access");
  });
});
