import { describe, expect, it } from "vitest";
import type {
  Analytics,
  BacktestDetail,
  BacktestPage,
  EvalDatasetCreate,
  EvalDatasetDetail,
  EvalDatasetPage,
} from "../api/types";
import analyticsOk from "@fixtures/analytics.ok.json";
import analyticsInsufficient from "@fixtures/analytics.insufficient.json";
import analyticsUnavailable from "@fixtures/analytics.unavailable.json";
import backtests from "@fixtures/backtests.list.json";
import queued from "@fixtures/backtest.queued.json";
import running from "@fixtures/backtest.running.json";
import completed from "@fixtures/backtest.completed.json";
import partial from "@fixtures/backtest.partial.json";
import failed from "@fixtures/backtest.failed.json";
import aborted from "@fixtures/backtest.aborted.json";
import datasets from "@fixtures/evaldatasets.list.json";
import draft from "@fixtures/evaldataset.draft.json";
import frozen from "@fixtures/evaldataset.frozen.json";
import create from "@fixtures/evaldataset.create.json";

// Compile-time, as in contract-types.test.ts: drift between a fixture and its type fails tsc.
const checked = {
  analytics: [analyticsOk, analyticsInsufficient, analyticsUnavailable] as Analytics[],
  backtests: backtests as BacktestPage,
  runs: [queued, running, completed, partial, failed, aborted] as BacktestDetail[],
  datasets: datasets as EvalDatasetPage,
  details: [draft, frozen] as EvalDatasetDetail[],
  create: create as EvalDatasetCreate,
};

describe("Wave 4 types match the published fixtures", () => {
  it("carries every IN-04 field on a dataset case, keyed by its discrepancy (B21)", () => {
    for (const detail of checked.details) {
      for (const c of detail.cases) {
        expect(Object.keys(c).sort()).toEqual(
          [
            "case_version",
            "discrepancy_id",
            "evidence_ref",
            "labelled_at",
            "labeller_id",
            "rationale",
            "reference",
          ],
        );
      }
    }
    expect(checked.create.cases.every((c) => !("labeller_id" in c))).toBe(true);
  });

  it("never shows closing-line value as a number (decision 5)", () => {
    const figures = [
      ...checked.analytics.map((a) => a.figures),
      ...checked.runs.flatMap((r) => (r.analytics ? [r.analytics] : [])),
    ];
    for (const f of figures) {
      expect(f.clv.state).toBe("unavailable");
      expect(f.clv.value).toBeNull();
      expect(f.clv.reason).toBeTruthy();
    }
  });
});
