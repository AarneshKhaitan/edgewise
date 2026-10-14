import { describe, expect, it } from "vitest";
import explained from "@fixtures/discrepancy.explained.json";
import detail from "@fixtures/discrepancy.detail.json";
import type { DiscrepancyDetail } from "../api/types";
import { EXPORT_FORMAT, exportFilename, reportCsv, reportJson, reportRecord } from "./reportExport";

const AT = new Date("2026-10-14T10:00:00.000Z");
const live = explained as DiscrepancyDetail;
const demo: DiscrepancyDetail = {
  ...live,
  origin: "demo",
  threshold_ref: "demo-world-policy-v1@df6fc760ade8",
  attribution: {
    ...live.attribution!,
    classification: "information_driven",
    evidence: [
      ...live.attribution!.evidence,
      {
        source_id: "edgewise-demo-simulated-news",
        source_ref: "demo-news-v1:event:x:session:1",
        title: "SIMULATED DEMO HEADLINE: x",
        available_at: "2026-10-14T06:58:01.000000Z",
      },
    ],
  },
};

describe("report export (revision 2.14)", () => {
  it("carries every field the report shows, exactly as served", () => {
    const r = reportRecord(live, AT);
    expect(r.format).toBe(EXPORT_FORMAT);
    expect(r.exported_at).toBe("2026-10-14T10:00:00.000Z");
    expect([r.discrepancy_id, r.event, r.outcome]).toEqual([live.id, live.event, live.outcome]);
    expect(r.venues).toEqual(
      live.venues.map((v) => ({
        venue: v.venue,
        implied_probability: v.price,
        quoted_at: v.observed_at,
        age_at_observation_seconds: v.freshness_seconds,
      })),
    );
    expect([r.observed_at, r.detected_at, r.threshold_ref]).toEqual([live.observed_at, live.detected_at, live.threshold_ref]);
    expect(r.explanation.classification).toBe(live.attribution!.classification);
    expect(r.explanation.confidence).toBe(live.attribution!.confidence);
    expect(r.explanation.cited_evidence.map((e) => e.source_ref)).toEqual(live.attribution!.evidence.map((e) => e.source_ref));
    expect(r.origin).toBe("live");
  });

  it("flags a live report as experimental, uncalibrated, and never simulated or a recommendation", () => {
    const f = reportRecord(live, AT).flags;
    expect(f).toMatchObject({
      screening_label: "experimental",
      experimental: true,
      confidence_calibrated: false,
      simulated_market_data: false,
      simulated_news_cited: false,
      trading_recommendation: false,
    });
  });

  it("flags a demo report's simulated data, simulated news and demo threshold", () => {
    const r = reportRecord(demo, AT);
    expect(r.origin).toBe("demo");
    expect(r.flags).toMatchObject({ simulated_market_data: true, simulated_news_cited: true, demo_threshold: true });
    expect(r.explanation.cited_evidence.at(-1)).toMatchObject({ simulated: true, title: "SIMULATED DEMO HEADLINE: x" });
    expect(exportFilename(r, "csv")).toBe(`edgewise-discrepancy-${demo.id}-demo.csv`);
  });

  it("exports an unexplained report with empty explanation fields, never invented ones", () => {
    const r = reportRecord(detail as DiscrepancyDetail, AT);
    expect(r.explanation).toMatchObject({ classification: null, confidence: null, narrative: null, cited_evidence: [] });
  });

  it("writes JSON that reads back to the same record", () => {
    const r = reportRecord(demo, AT);
    expect(JSON.parse(reportJson(r))).toEqual(r);
  });

  it("writes one CSV row per venue, quoting commas and neutralising formulas", () => {
    const tricky: DiscrepancyDetail = { ...demo, event: '=HYPERLINK("x"), "quoted"', outcome: "-1 point, maybe" };
    const csv = reportCsv(reportRecord(tricky, AT));
    const lines = csv.trimEnd().split("\r\n");
    expect(lines).toHaveLength(1 + demo.venues.length);
    expect(lines[0].split(",")).toContain("origin");
    expect(lines[1]).toContain(`"'=HYPERLINK(""x""), ""quoted"""`); // text, never a formula
    expect(lines[1]).toContain('"-1 point, maybe"'); // a leading minus on a number-like value stays
    expect(lines[1]).toContain(",demo,");
    expect(lines[1]).toContain("simulated");
  });
});
