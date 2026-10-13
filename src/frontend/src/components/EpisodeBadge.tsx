import type { EpisodeCloseReason, EpisodeState, Mode, Origin } from "../api/types";
import { DEMO_DATA } from "../lib/dataSource";
import { formatTime } from "../lib/format";

/** Close reasons in words. scope_finalized is NOT a resolution: processing ended while the
 * divergence persisted (Wave 3 §3.6), so it must never read like "resolved". */
export const CLOSE_REASON_TEXT: Record<EpisodeCloseReason, string> = {
  below_threshold_three_cycles: "closed: below threshold for three comparable cycles",
  scope_finalized: "closed when processing ended while the divergence persisted (not a resolution)",
};

/** Revision 2.14 row 6: a record from a demo session, which replayed recorded venue bodies. Shown
 * wherever such a record appears, so a demo is never mistaken for a live capture. Live shows nothing. */
export function OriginTag({ origin }: { origin: Origin }) {
  if (origin !== "demo") return null;
  return (
    <span
      className="badge badge-demo"
      data-testid="origin-demo"
      title="Demo session: venue bodies recorded in an earlier live session, replayed with no network call"
    >
      Demo
    </span>
  );
}

/** Revision 2.14 row 6: a demo record says so above everything else on its page. */
export function DemoNote({ what = "These prices" }: { what?: string }) {
  return (
    <p className="demo-note" data-testid="demo-note">
      <strong>Demo session.</strong> {what} come from venue bodies recorded in an earlier live session and replayed
      with no network call. This is not a live capture.
    </p>
  );
}

/** The live/replay mode and the origin, from the payload and never inferred (BR-08, PROC-03). */
export function ModeTag({ mode, origin = "live", demo = DEMO_DATA }: { mode: Mode; origin?: Origin; demo?: boolean }) {
  if (mode === "replay") return <span className="badge badge-replay">Replay — not live</span>;
  if (origin === "demo") return <OriginTag origin={origin} />;
  return (
    <span className="badge badge-live" title={demo ? "Recorded as live in a published fixture" : undefined}>
      Live{demo && <span className="badge-aside"> (fixture record)</span>}
    </span>
  );
}

/** B18: the episode a discrepancy belongs to, its revision, and whether it is live or replay. */
export function EpisodeBadge({
  episodeId,
  state,
  closeReason,
  openedAt,
  revision,
  revisionCount,
  mode,
  origin,
}: {
  episodeId: string;
  state: EpisodeState;
  closeReason: EpisodeCloseReason | null;
  openedAt: string;
  revision: number;
  revisionCount: number;
  mode: Mode;
  origin: Origin;
}) {
  return (
    <div className="episode-status" data-testid="episode" data-state={state} data-mode={mode} data-origin={origin}>
      <ModeTag mode={mode} origin={origin} />
      <span>
        Episode {episodeId}{" "}
        {state === "open" ? "open" : CLOSE_REASON_TEXT[closeReason ?? "scope_finalized"]} · opened{" "}
        {formatTime(openedAt)} · revision {revision} of {revisionCount}
      </span>
    </div>
  );
}
