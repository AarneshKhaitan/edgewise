import { fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import detail from "@fixtures/discrepancy.detail.json";
import explained from "@fixtures/discrepancy.explained.json";
import unresolved from "@fixtures/discrepancy.explained-unresolved.json";
import deferred from "@fixtures/discrepancy.explanation-deferred.json";
import { fail, mockApi, ok, renderAt } from "../test/harness";
import { FIRST_PARTY_NOTE, FIRST_PARTY_SOURCE } from "./ReportView";

const at = (id: string) => `/api/discrepancies/${id}`;

describe("report (UC2)", () => {
  it("renders prices, divergence, threshold provenance and no fabricated explanation", async () => {
    mockApi({ [at("d-1006")]: ok(detail) });
    renderAt("/d/d-1006");

    const prices = await screen.findByRole("table", { name: "Compared prices" });
    expect(within(prices).getByText("venue-a")).toBeInTheDocument();
    expect(within(prices).getByText("62.0%")).toBeInTheDocument();
    expect(screen.getByText("Divergence: 7.0 pts")).toBeInTheDocument();

    expect(screen.getByText("Experimental screening")).toBeInTheDocument();
    expect(screen.getByText("synthetic-wave2-v1")).toBeInTheDocument();
    expect(screen.getByText("synthetic-wave2-v1").parentElement).toHaveTextContent("Threshold: synthetic-wave2-v1");
    expect(screen.queryByTestId("demo-threshold")).toBeNull(); // an ordinary reference is not tagged
    expect(screen.getByText(/Explanation not requested/)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Evidence" })).toBeNull();
  });

  it("shows the episode, its revision and the live mode (B18)", async () => {
    mockApi({ [at("d-1006")]: ok(detail) });
    renderAt("/d/d-1006");
    const episode = await screen.findByTestId("episode");
    expect(episode).toHaveTextContent("Episode e-11 open");
    expect(episode).toHaveTextContent("revision 1 of 1");
    expect(episode).toHaveTextContent("Live");
  });

  it("still shows price data when explanations are not requested", async () => {
    mockApi({ [at("d-1006")]: ok(detail) });
    renderAt("/d/d-1006");
    expect(await screen.findByRole("table", { name: "Compared prices" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("renders a supported explanation with its cited evidence in cited order (B19)", async () => {
    mockApi({ [at("d-2001")]: ok(explained) });
    renderAt("/d/d-2001");
    expect(await screen.findByTestId("classification")).toHaveTextContent(
      "Information-driven · confidence 72% (experimental)",
    );
    const evidence = screen.getByRole("list", { name: "Evidence" });
    const items = within(evidence).getAllByRole("listitem");
    expect(items.map((i) => i.getAttribute("title"))).toEqual(["item-1", "item-2"]); // cited order
    expect(items[0]).toHaveTextContent("Fixture news item: rate-decision preview"); // the stored title
    expect(screen.getByText(/Explanation available/)).toBeInTheDocument();
  });

  it("renders unresolved as a result with no confidence and no evidence list", async () => {
    mockApi({ [at("d-2002")]: ok(unresolved) });
    renderAt("/d/d-2002");
    expect(await screen.findByTestId("classification")).toHaveTextContent(
      "Unresolved — the evidence does not support a cause",
    );
    expect(screen.getByTestId("classification")).not.toHaveTextContent("confidence");
    expect(screen.queryByRole("list", { name: "Evidence" })).toBeNull();
  });

  it("renders a deferral as an operational state, never as a result", async () => {
    mockApi({ [at("d-2003")]: ok(deferred) });
    renderAt("/d/d-2003");
    expect(
      await screen.findByText(/Explanation deferred — budget or provider limit, not a result/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Explanation" })).toBeNull();
    expect(screen.queryByTestId("classification")).toBeNull();
  });

  it.each([
    ["queued", /Explanation queued/],
    ["running", /Explanation in progress/],
    ["failed", /Explanation failed — no result was recorded/],
  ] as const)("renders %s as its own operational state, never a result (D-2)", async (state, copy) => {
    mockApi({ [at("d-1006")]: ok({ ...detail, explanation_state: state }) });
    renderAt("/d/d-1006");
    expect(await screen.findByText(copy)).toBeInTheDocument();
    expect(screen.queryByTestId("classification")).toBeNull();
  });

  it("says no explanation worker has picked up a job still queued after 30 seconds", async () => {
    const old = new Date(Date.now() - 5 * 60_000).toISOString();
    mockApi({ [at("d-1006")]: ok({ ...detail, explanation_state: "queued", detected_at: old }) });
    renderAt("/d/d-1006");
    expect(await screen.findByTestId("no-explain-worker")).toHaveTextContent(
      "no explanation worker has picked this up yet",
    );
  });

  it("shows no worker warning while a job is freshly queued or in any other state", async () => {
    const now = new Date().toISOString();
    mockApi({ [at("d-1006")]: ok({ ...detail, explanation_state: "queued", detected_at: now }) });
    renderAt("/d/d-1006");
    await screen.findByText(/Explanation queued/);
    expect(screen.queryByTestId("no-explain-worker")).toBeNull();
  });

  it("never warns about the worker when the job is running, even late", async () => {
    const old = new Date(Date.now() - 5 * 60_000).toISOString();
    mockApi({ [at("d-1006")]: ok({ ...detail, explanation_state: "running", detected_at: old }) });
    renderAt("/d/d-1006");
    await screen.findByText(/Explanation in progress/);
    expect(screen.queryByTestId("no-explain-worker")).toBeNull();
  });

  it("labels first-party market evidence as context, not proof (revision 2.13)", async () => {
    const attribution = {
      ...explained.attribution,
      classification: "liquidity_driven",
      evidence: explained.attribution.evidence.map((e) => ({ ...e, source_id: FIRST_PARTY_SOURCE })),
    };
    mockApi({ [at("d-2001")]: ok({ ...explained, attribution }) });
    renderAt("/d/d-2001");
    expect(await screen.findByTestId("first-party-note")).toHaveTextContent(FIRST_PARTY_NOTE);
    expect(screen.getByTestId("classification")).toHaveTextContent("(experimental)");
  });

  it("does not label news or mixed evidence as first-party", async () => {
    mockApi({ [at("d-2001")]: ok(explained) });
    renderAt("/d/d-2001");
    await screen.findByTestId("classification");
    expect(screen.queryByTestId("first-party-note")).toBeNull();
  });

  it("renders not found as a state with a way back", async () => {
    mockApi({ [at("nope")]: fail(404) });
    renderAt("/d/nope");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
    expect(screen.getByRole("link", { name: "Back to Feed" })).toHaveAttribute("href", "/");
  });

  it("renders 403 as an access state", async () => {
    mockApi({ [at("d-1006")]: fail(403) });
    renderAt("/d/d-1006");
    expect(await screen.findByRole("alert")).toHaveTextContent("You do not have access");
  });
});

describe("export report (revision 2.14)", () => {
  it("downloads the report as JSON and CSV with its origin in the file name", async () => {
    const saved: { name: string; text: string }[] = [];
    let blob: Blob | undefined;
    const create = URL.createObjectURL;
    const revoke = URL.revokeObjectURL;
    URL.createObjectURL = (b: Blob) => ((blob = b), "blob:x");
    URL.revokeObjectURL = () => {};
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      saved.push({ name: this.download, text: "" });
    });
    mockApi({ [at("d-2001")]: ok(explained) });
    renderAt("/d/d-2001");
    const group = await screen.findByRole("group", { name: "Export report" });
    fireEvent.click(within(group).getByRole("button", { name: "JSON" }));
    const json = JSON.parse(await blob!.text());
    fireEvent.click(within(group).getByRole("button", { name: "CSV" }));
    const csv = await blob!.text();
    expect(saved.map((s) => s.name)).toEqual([
      `edgewise-discrepancy-${explained.id}-live.json`,
      `edgewise-discrepancy-${explained.id}-live.csv`,
    ]);
    expect(json).toMatchObject({ discrepancy_id: explained.id, origin: "live", flags: { experimental: true } });
    expect(csv.split("\r\n")[0]).toContain("classification");
    click.mockRestore();
    URL.createObjectURL = create;
    URL.revokeObjectURL = revoke;
  });
});
