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
import supported from "@fixtures/discrepancy.supported.json";
import unresolved from "@fixtures/discrepancy.unresolved.json";
import inFlight from "@fixtures/discrepancy.in_flight.json";
import deferred from "@fixtures/discrepancy.deferred.json";
import failed from "@fixtures/discrepancy.failed.json";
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
  details: [supported, unresolved, inFlight, deferred, failed] as DiscrepancyDetail[],
  feeds: feeds as FeedsHealth,
  sessionsList: sessionsList as SessionPage,
  sessions: [sessionSealed, sessionFailed] as SessionDetail[],
  me: [meAnalyst, mePending] as Me[],
};

describe("types match the published fixtures", () => {
  it("covers every explanation state the contract defines", () => {
    const states = new Set(checked.feedPage.items.map((i) => i.explanation_state));
    expect(states).toEqual(new Set(["queued", "running", "done", "deferred", "failed"]));
    const classes = new Set(checked.feedPage.items.map((i) => i.classification));
    expect(classes).toEqual(new Set([null, "supported", "unresolved"]));
  });
});
