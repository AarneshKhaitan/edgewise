import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import analyticsOk from "@fixtures/analytics.ok.json";
import analyticsNone from "@fixtures/analytics.unavailable.json";
import backtestsList from "@fixtures/backtests.list.json";
import backtestQueued from "@fixtures/backtest.queued.json";
import backtestCompleted from "@fixtures/backtest.completed.json";
import backtestFailed from "@fixtures/backtest.failed.json";
import datasetsList from "@fixtures/evaldatasets.list.json";
import datasetDraft from "@fixtures/evaldataset.draft.json";
import datasetFrozen from "@fixtures/evaldataset.frozen.json";
import detail from "@fixtures/discrepancy.detail.json";
import type { Analytics, BacktestDetail, BacktestPage, DiscrepancyDetail, EvalDatasetDetail, EvalDatasetPage } from "../api/types";
import { ME, fail, mockApi, ok, renderAt } from "../test/harness";

// Typed here so tsc fails if a fixture and the hand-written types disagree.
const runs = backtestsList as BacktestPage;
const queued = backtestQueued as BacktestDetail;
const draft = datasetDraft as EvalDatasetDetail;
const frozen = datasetFrozen as EvalDatasetDetail;

describe("analytics (UC4, OUT-03)", () => {
  it("shows every figure with its numerator and denominator, from the latest completed run", async () => {
    mockApi({ "/api/analytics": ok(analyticsOk as Analytics) });
    renderAt("/analytics");
    const figures = await screen.findAllByTestId("figure");
    expect(figures).toHaveLength(5);
    const labels = figures.map((f) => within(f).getByRole("heading").textContent);
    expect(labels).toEqual([
      "Attribution coverage",
      "Explanation accuracy",
      "Reference ambiguity",
      "Model unresolved",
      "Closing-line value",
    ]);
    expect(figures[1]).toHaveTextContent("70.0%");
    expect(figures[1]).toHaveTextContent("63 of 90");
    expect(figures[4]).toHaveAttribute("data-state", "unavailable"); // CLV: never a number
    expect(figures[4]).toHaveTextContent("closing-line value is not computed in Wave 4");
    expect(screen.getByTestId("analytics-source")).toHaveTextContent("the latest completed run");
    expect(screen.getByText(/no significance, calibration or final accuracy is claimed/)).toBeInTheDocument();
  });

  it("says why every figure is missing when no run has completed, never showing zero", async () => {
    mockApi({ "/api/analytics": ok(analyticsNone as Analytics) });
    renderAt("/analytics");
    const figures = await screen.findAllByTestId("figure");
    expect(figures.every((f) => f.getAttribute("data-state") === "unavailable")).toBe(true);
    expect(screen.getByTestId("analytics-source")).toHaveTextContent("No backtest has completed yet");
    expect(screen.queryByText("0.0%")).toBeNull();
  });

  it("shows the error state when analytics cannot be read", async () => {
    mockApi({ "/api/analytics": fail(503) });
    renderAt("/analytics");
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});

describe("backtests (PROC-06, revision 2.14)", () => {
  it("lists runs with their state and counts", async () => {
    mockApi({ "/api/backtests": ok(runs), "/api/eval-datasets": fail(403) });
    renderAt("/backtests");
    const rows = await screen.findAllByTestId("backtest");
    expect(rows).toHaveLength(runs.items.length);
    expect(within(rows[0]).getByTestId("run-state")).toHaveTextContent("Completed");
    expect(within(rows[1]).getByTestId("run-state")).toHaveTextContent("Running");
  });

  /** Choose a frozen dataset in the start form once the list has loaded (revision 2.14, row 4). */
  async function chooseDataset(form: HTMLElement, id: string) {
    const select = within(form).getByRole("combobox", { name: /Frozen dataset/ });
    await waitFor(() => expect(select.querySelector(`option[value="${id}"]`)).not.toBeNull());
    fireEvent.change(select, { target: { value: id } });
  }

  it("an analyst chooses a frozen dataset, never types an id, and is taken to the queued run", async () => {
    const { requests } = mockApi({
      "/api/backtests": (_url, init) => (init?.method === "POST" ? { status: 202, body: queued.backtest } : ok(runs)),
      "/api/eval-datasets": ok(datasetsList as EvalDatasetPage),
      [`/api/backtests/${queued.backtest.id}`]: ok(queued),
    });
    renderAt("/backtests");
    const form = await screen.findByRole("form", { name: "Start a backtest" });
    expect(within(form).queryByLabelText(/Frozen dataset id/)).toBeNull();
    await chooseDataset(form, "ds-2");
    fireEvent.change(within(form).getByLabelText(/Note/), { target: { value: "demo run" } });
    fireEvent.click(within(form).getByRole("button", { name: "Start backtest" }));
    expect(await screen.findByRole("heading", { name: `Backtest #${queued.backtest.id}` })).toBeInTheDocument();
    const post = requests.find((r) => r.method === "POST");
    expect(post?.url.pathname).toBe("/api/backtests");
    expect(post?.body).toEqual({ dataset_id: "ds-2", note: "demo run" });
    expect(screen.getByText(/executed by the controlled worker/)).toBeInTheDocument();
  });

  it("offers frozen datasets only, by name and case count", async () => {
    mockApi({ "/api/backtests": ok(runs), "/api/eval-datasets": ok(datasetsList as EvalDatasetPage) });
    renderAt("/backtests");
    const select = await screen.findByRole("combobox", { name: /Frozen dataset/ });
    const frozenNames = (datasetsList as EvalDatasetPage).items.filter((d) => d.state === "frozen").map((d) => d.name);
    await waitFor(() =>
      expect(
        Array.from(select.querySelectorAll("option"))
          .slice(1)
          .map((o) => o.textContent?.split(" · ")[0]),
      ).toEqual(frozenNames),
    );
  });

  it("falls back to a typed id only when the dataset list cannot be read", async () => {
    mockApi({ "/api/backtests": ok(runs), "/api/eval-datasets": fail(503) });
    renderAt("/backtests");
    expect(await screen.findByLabelText(/Frozen dataset id/)).toBeInTheDocument();
  });

  it("a refused start shows the API's reason and stays on the page", async () => {
    mockApi({
      "/api/backtests": (_url, init) =>
        init?.method === "POST"
          ? { status: 422, body: { error: { code: "validation_failed", message: "dataset ds-2 is not frozen", request_id: "r" } } }
          : ok(runs),
      "/api/eval-datasets": ok(datasetsList as EvalDatasetPage),
    });
    renderAt("/backtests");
    const form = await screen.findByRole("form", { name: "Start a backtest" });
    await chooseDataset(form, "ds-2");
    fireEvent.click(within(form).getByRole("button", { name: "Start backtest" }));
    expect(await within(form).findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Backtests" })).toBeInTheDocument();
  });

  it("shows each case with the model's explanation, and why a case was deferred", async () => {
    mockApi({ "/api/backtests/12": ok(backtestCompleted as BacktestDetail) });
    renderAt("/backtests/12");
    const cases = await screen.findAllByTestId("run-case");
    expect(cases).toHaveLength((backtestCompleted as BacktestDetail).cases.length);
    expect(within(cases[0]).getByTestId("classification")).toHaveTextContent("Liquidity-driven · confidence 72% (experimental)");
    expect(within(cases[0]).getByRole("link", { name: /Discrepancy #d-2001/ })).toHaveAttribute("href", "/d/d-2001");
    expect(cases[1]).toHaveTextContent("the model was switched off for this run");
    // the label each case was scored on is never shown on the run page
    expect(cases.every((c) => !/reference/i.test(c.textContent ?? ""))).toBe(true);
  });

  it("says so when a queued run has waited too long for a worker", async () => {
    const stale = { ...queued, backtest: { ...queued.backtest, created_at: new Date(Date.now() - 120_000).toISOString() } };
    mockApi({ [`/api/backtests/${queued.backtest.id}`]: ok(stale) });
    renderAt(`/backtests/${queued.backtest.id}`);
    expect(await screen.findByTestId("no-worker-note")).toHaveTextContent("no worker has picked this run up yet");
  });

  it("does not warn about a run that was only just queued", async () => {
    const fresh = { ...queued, backtest: { ...queued.backtest, created_at: new Date().toISOString() } };
    mockApi({ [`/api/backtests/${queued.backtest.id}`]: ok(fresh) });
    renderAt(`/backtests/${queued.backtest.id}`);
    await screen.findByRole("heading", { name: `Backtest #${queued.backtest.id}` });
    expect(screen.queryByTestId("no-worker-note")).toBeNull();
  });

  it("a completed run shows its own figures; a failed run shows why", async () => {
    mockApi({ "/api/backtests/12": ok(backtestCompleted as BacktestDetail) });
    renderAt("/backtests/12");
    expect(await screen.findAllByTestId("figure")).toHaveLength(5);
    mockApi({ "/api/backtests/15": ok(backtestFailed as BacktestDetail) });
    renderAt("/backtests/15");
    expect(await screen.findByText(/Failed: /)).toBeInTheDocument();
  });
});

describe("datasets (UC12, privileged)", () => {
  it("an administrator creates a draft with every IN-04 field the caller supplies", async () => {
    const { requests } = mockApi({
      "/api/me": ok(ME.privileged),
      "/api/eval-datasets": (_url, init) =>
        init?.method === "POST" ? { status: 201, body: draft.dataset } : ok(datasetsList as EvalDatasetPage),
      [`/api/eval-datasets/${draft.dataset.id}`]: ok(draft),
    });
    renderAt("/datasets");
    const form = await screen.findByRole("form", { name: "Create a dataset" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "holdout-demo" } });
    const row = within(form).getByRole("group", { name: "Case 1" });
    fireEvent.change(within(row).getByLabelText("Discrepancy"), { target: { value: "18" } });
    fireEvent.change(within(row).getByLabelText("Reference"), { target: { value: "liquidity_driven" } });
    fireEvent.change(within(row).getByLabelText("Rationale"), { target: { value: "thin Kalshi book" } });
    fireEvent.change(within(row).getByLabelText("Evidence reference"), { target: { value: "note:18" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create draft" }));
    expect(await screen.findByRole("heading", { name: draft.dataset.name })).toBeInTheDocument();
    const post = requests.find((r) => r.method === "POST");
    const body = post?.body as { name: string; cases: Record<string, string>[] };
    expect(body.name).toBe("holdout-demo");
    expect(body.cases).toHaveLength(1);
    expect(body.cases[0]).toMatchObject({
      discrepancy_id: "18",
      reference: "liquidity_driven",
      rationale: "thin Kalshi book",
      evidence_ref: "note:18",
      case_version: "v1",
    });
    expect(Number.isNaN(Date.parse(body.cases[0].labelled_at))).toBe(false);
    expect(body.cases[0]).not.toHaveProperty("labeller_id"); // the caller, never client-asserted
  });

  it("freezing needs an explicit confirmation and sends the count that was shown", async () => {
    const { requests } = mockApi({
      "/api/me": ok(ME.privileged),
      [`/api/eval-datasets/${draft.dataset.id}`]: ok(draft),
      [`/api/eval-datasets/${draft.dataset.id}/freeze`]: ok(frozen.dataset),
      "/api/eval-datasets": ok(datasetsList as EvalDatasetPage),
    });
    renderAt(`/datasets/${draft.dataset.id}`);
    const form = await screen.findByRole("form", { name: "Freeze this dataset" });
    const button = within(form).getByRole("button", { name: "Freeze dataset" });
    expect(button).toBeDisabled();
    fireEvent.click(within(form).getByRole("checkbox"));
    fireEvent.click(button);
    await waitFor(() => expect(requests.some((r) => r.url.pathname.endsWith("/freeze"))).toBe(true));
    const post = requests.find((r) => r.url.pathname.endsWith("/freeze"));
    expect(post?.body).toEqual({ confirm: true, expected_case_count: draft.dataset.case_count });
  });

  it("a frozen dataset offers a backtest instead of freezing", async () => {
    mockApi({ "/api/me": ok(ME.privileged), [`/api/eval-datasets/${frozen.dataset.id}`]: ok(frozen), "/api/eval-datasets": ok(datasetsList as EvalDatasetPage) });
    renderAt(`/datasets/${frozen.dataset.id}`);
    expect(await screen.findByRole("form", { name: "Start a backtest" })).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Freeze this dataset" })).toBeNull();
    expect(screen.getAllByTestId("case")).toHaveLength(frozen.cases.length);
  });

  it("an analyst sees every dataset but cannot create one", async () => {
    mockApi({ "/api/eval-datasets": ok(datasetsList as EvalDatasetPage) });
    renderAt("/datasets");
    expect(await screen.findAllByTestId("dataset")).toHaveLength((datasetsList as EvalDatasetPage).items.length);
    expect(screen.getByTestId("datasets-note")).toHaveTextContent("created and labelled by administrators");
    expect(screen.queryByRole("form", { name: "Create a dataset" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("an analyst opening a dataset's labelled cases is told they are an administrator's", async () => {
    mockApi({ "/api/eval-datasets/ds-2": fail(403) });
    renderAt("/datasets/ds-2");
    expect(await screen.findByText(/labelled cases are visible to administrators only/)).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent("You do not have access");
  });
});

describe("report labels (revision 2.14)", () => {
  const at = (id: string) => `/api/discrepancies/${id}`;

  it("tags a demo or provisional threshold and shows market time beside decision time", async () => {
    const report: DiscrepancyDetail = {
      ...(detail as DiscrepancyDetail),
      threshold_ref: "wave4-demo-policy-v1-0.01-provisional",
      observed_at: "2026-10-13T11:52:31.000000Z",
      detected_at: "2026-10-13T11:57:31.000000Z",
    };
    mockApi({ [at("d-1006")]: ok(report) });
    renderAt("/d/d-1006");
    expect(await screen.findByTestId("demo-threshold")).toHaveTextContent("Demo threshold");
    const observed = screen.getByTestId("observed");
    expect(observed).toHaveTextContent("market observed 2026-10-13 11:52:31 UTC");
    expect(observed).toHaveTextContent("detector decided 2026-10-13 11:57:31 UTC");
  });

  it("does not tag the approved policy, nor repeat the time when the two agree", async () => {
    const report: DiscrepancyDetail = { ...(detail as DiscrepancyDetail), threshold_ref: "wave2-live-policy-v2@eab6a85dabf2" };
    mockApi({ [at("d-1006")]: ok(report) });
    renderAt("/d/d-1006");
    await screen.findByTestId("observed");
    expect(screen.queryByTestId("demo-threshold")).toBeNull();
    expect(screen.getByTestId("observed")).not.toHaveTextContent("detector decided");
  });
});
