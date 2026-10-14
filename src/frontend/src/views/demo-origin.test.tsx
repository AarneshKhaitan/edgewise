import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import backtestsList from "@fixtures/backtests.list.json";
import backtestCompleted from "@fixtures/backtest.completed.json";
import analyticsOk from "@fixtures/analytics.ok.json";
import datasetsList from "@fixtures/evaldatasets.list.json";
import datasetFrozen from "@fixtures/evaldataset.frozen.json";
import detail from "@fixtures/discrepancy.detail.json";
import explained from "@fixtures/discrepancy.explained.json";
import feedPage from "@fixtures/discrepancies.page.json";
import type {
  BacktestDetail,
  BacktestPage,
  DiscrepancyDetail,
  DiscrepancyPage,
  EvalDatasetDetail,
  EvalDatasetPage,
} from "../api/types";
import { ME, mockApi, ok, renderAt } from "../test/harness";
import { DEMO_NEWS_SOURCE } from "./ReportView";

/** Revision 2.14 row 6: a record from a demo session is labelled Demo wherever it appears, from
 * the payload's own `origin` -- never inferred -- and a live record carries no such label. */

const asDemo = <T extends { origin: string }>(x: T): T => ({ ...x, origin: "demo" });

describe("demo origin", () => {
  it("tags a demo episode in the feed and leaves live episodes untagged", async () => {
    const page = structuredClone(feedPage) as DiscrepancyPage;
    const demoEpisode = page.items[0].episode_id;
    page.items = page.items.map((d) => (d.episode_id === demoEpisode ? asDemo(d) : d));
    mockApi({ "/api/discrepancies": ok(page) });
    renderAt("/");
    const cards = await screen.findAllByTestId("episode-card");
    const tagged = cards.filter((c) => within(c).queryAllByTestId("origin-demo").length > 0);
    expect(tagged).toHaveLength(1);
    expect(cards.length).toBeGreaterThan(1);
  });

  it("puts the demo note at the top of a demo report", async () => {
    const demo = asDemo(detail as DiscrepancyDetail);
    mockApi({ [`/api/discrepancies/${demo.id}`]: ok(demo) });
    renderAt(`/d/${demo.id}`);
    expect(await screen.findByTestId("demo-note")).toHaveTextContent("This is not a live capture");
    expect(within(screen.getByTestId("episode")).getByTestId("origin-demo")).toBeInTheDocument();
  });

  it("shows no demo note on a live report", async () => {
    const live = detail as DiscrepancyDetail;
    mockApi({ [`/api/discrepancies/${live.id}`]: ok(live) });
    renderAt(`/d/${live.id}`);
    await screen.findByTestId("episode");
    expect(screen.queryByTestId("demo-note")).toBeNull();
    expect(screen.queryByTestId("origin-demo")).toBeNull();
  });

  it("tags a demo dataset in the list, in the backtest dropdown and on its own page", async () => {
    const list = datasetsList as EvalDatasetPage;
    const demo = list.items.find((d) => d.origin === "demo")!;
    mockApi({ "/api/me": ok(ME.privileged), "/api/eval-datasets": ok(list) });
    renderAt("/datasets");
    const rows = await screen.findAllByTestId("dataset");
    const row = rows.find((r) => r.textContent?.includes(demo.name))!;
    expect(within(row).getByTestId("origin-demo")).toBeInTheDocument();
    expect(rows.filter((r) => within(r).queryByTestId("origin-demo"))).toHaveLength(1);

    mockApi({ "/api/backtests": ok(backtestsList), "/api/eval-datasets": ok(list) });
    renderAt("/backtests");
    const select = await screen.findAllByRole("combobox", { name: /Frozen dataset/ });
    await waitFor(() =>
      expect(Array.from(select.at(-1)!.querySelectorAll("option")).map((o) => o.textContent)).toContain(
        `${demo.name} · ${demo.case_count} ${demo.case_count === 1 ? "case" : "cases"} · Demo`,
      ),
    );

    const frozen = datasetFrozen as EvalDatasetDetail;
    mockApi({
      "/api/me": ok(ME.privileged),
      [`/api/eval-datasets/${frozen.dataset.id}`]: ok({ ...frozen, dataset: asDemo(frozen.dataset) }),
    });
    renderAt(`/datasets/${frozen.dataset.id}`);
    expect(await screen.findByTestId("demo-note")).toHaveTextContent("Cases in this dataset");
  });

  it("tags a run on a demo dataset in the run list", async () => {
    const runs = structuredClone(backtestsList) as BacktestPage;
    runs.items[0] = asDemo(runs.items[0]);
    mockApi({ "/api/backtests": ok(runs), "/api/eval-datasets": ok(datasetsList) });
    renderAt("/backtests");
    const rows = await screen.findAllByTestId("backtest");
    expect(within(rows[0]).getByTestId("origin-demo")).toBeInTheDocument();
  });

  it("puts the demo note on a demo run's page", async () => {
    const run = backtestCompleted as BacktestDetail;
    const demoRun = { ...run, backtest: asDemo(run.backtest) };
    mockApi({ [`/api/backtests/${run.backtest.id}`]: ok(demoRun), "/api/eval-datasets": ok(datasetsList) });
    renderAt(`/backtests/${run.backtest.id}`);
    expect(await screen.findByTestId("demo-note")).toHaveTextContent("This run's cases");
  });

  it("says when the analytics figures come from a demo run", async () => {
    const run = backtestCompleted as BacktestDetail;
    const demoRun = { ...run, backtest: asDemo(run.backtest) };
    const runId = String(analyticsOk.metadata.run_id);
    mockApi({ "/api/analytics": ok(analyticsOk), [`/api/backtests/${runId}`]: ok(demoRun) });
    renderAt("/analytics");
    expect(await screen.findByTestId("demo-note")).toHaveTextContent("The cases behind these figures");
  });
});

describe("simulated demo news (revision 2.14 row 8)", () => {
  it("labels a simulated headline as simulated, never as reporting", async () => {
    const base = explained as DiscrepancyDetail;
    const cited = base.attribution!.evidence[0];
    const demo: DiscrepancyDetail = {
      ...asDemo(base),
      attribution: {
        ...base.attribution!,
        classification: "information_driven",
        evidence: [
          { ...cited, source_id: DEMO_NEWS_SOURCE, source_ref: "demo-news-v1:event:x:session:1", title: "SIMULATED DEMO HEADLINE: x" },
        ],
      },
    };
    mockApi({ [`/api/discrepancies/${demo.id}`]: ok(demo) });
    renderAt(`/d/${demo.id}`);
    const evidence = await screen.findByRole("list", { name: "Evidence" });
    expect(evidence).toHaveTextContent("Simulated demo news (not real reporting)");
    expect(evidence).toHaveTextContent("SIMULATED DEMO HEADLINE");
  });
});
