import { describe, expect, it } from "vitest";
import type {
  DiscrepancyDetail,
  DiscrepancyPage,
  FeedsHealth,
  Me,
  SessionDetail,
  SessionPage,
} from "../api/types";
import feedPage from "@fixtures/discrepancies.page.json";
import feedEmpty from "@fixtures/discrepancies.empty.json";
import discrepancyDetail from "@fixtures/discrepancy.detail.json";
import explained from "@fixtures/discrepancy.explained.json";
import explainedUnresolved from "@fixtures/discrepancy.explained-unresolved.json";
import explanationDeferred from "@fixtures/discrepancy.explanation-deferred.json";
import explanationsPage from "@fixtures/discrepancies.explanations.page.json";
import feeds from "@fixtures/feeds.health.json";
import sessionsList from "@fixtures/sessions.list.json";
import sessionSealed from "@fixtures/sessions.sealed.json";
import sessionFailed from "@fixtures/sessions.failed.json";
import meAnalyst from "@fixtures/me.analyst.json";
import mePending from "@fixtures/me.pending.json";

// Compile-time: each assignment fails `tsc --noEmit` (and so `npm run build`) if the fixture's shape
// and the hand-written type disagree. That is the guard against silent drift from the contract.
const checked = {
  feedPage: feedPage as DiscrepancyPage,
  feedEmpty: feedEmpty as DiscrepancyPage,
  details: [discrepancyDetail] as DiscrepancyDetail[],
  explained: [explained, explainedUnresolved, explanationDeferred] as DiscrepancyDetail[],
  explanationsPage: explanationsPage as DiscrepancyPage,
  feeds: feeds as FeedsHealth,
  sessionsList: sessionsList as SessionPage,
  sessions: [sessionSealed, sessionFailed] as SessionDetail[],
  me: [meAnalyst, mePending] as Me[],
};

describe("types match the published fixtures", () => {
  it("labels experimental screening and truthfully reports no explanation request", () => {
    const states = new Set(checked.feedPage.items.map((i) => i.explanation_state));
    expect(states).toEqual(new Set(["not_requested"]));
    expect(checked.feedPage.items.every((i) => i.screening_label === "experimental")).toBe(true);
    expect(checked.feedPage.items.every((i) => i.threshold_ref.length > 0)).toBe(true);
    expect(checked.details[0].attribution).toBeNull();
  });

  it("carries a result exactly when the explanation is done (B19)", () => {
    for (const d of checked.explained) {
      expect(d.attribution !== null).toBe(d.explanation_state === "done");
    }
    const [supported, unresolved] = checked.explained;
    expect(supported.attribution?.evidence.length).toBeGreaterThan(0);
    expect(unresolved.attribution?.classification).toBe("unresolved");
    expect(unresolved.attribution?.confidence).toBeNull();
    const states = checked.explanationsPage.items.map((i) => i.explanation_state);
    expect(states).toEqual(["queued", "running", "failed"]);
  });
});
