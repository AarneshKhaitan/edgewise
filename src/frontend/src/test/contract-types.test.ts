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
});
