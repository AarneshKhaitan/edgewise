import type { EpisodeCloseReason, EpisodeState, Mode } from "../api/types";
import { DEMO_DATA } from "../lib/dataSource";
import { formatTime } from "../lib/format";

/** Close reasons in words. scope_finalized is NOT a resolution: processing ended while the
 * divergence persisted (Wave 3 §3.6), so it must never read like "resolved". */
export const CLOSE_REASON_TEXT: Record<EpisodeCloseReason, string> = {
  below_threshold_three_cycles: "closed: below threshold for three comparable cycles",
  scope_finalized: "closed when processing ended while the divergence persisted (not a resolution)",
};

/** The live/replay mode, from the payload and never inferred (BR-08, PROC-03). */
export function ModeTag({ mode, demo = DEMO_DATA }: { mode: Mode; demo?: boolean }) {
  if (mode === "replay") return <span className="badge badge-replay">Replay — not live</span>;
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
}: {
  episodeId: string;
  state: EpisodeState;
  closeReason: EpisodeCloseReason | null;
  openedAt: string;
  revision: number;
  revisionCount: number;
  mode: Mode;
}) {
  return (
    <div className="episode-status" data-testid="episode" data-state={state} data-mode={mode}>
      <ModeTag mode={mode} />
      <span>
        Episode {episodeId}{" "}
        {state === "open" ? "open" : CLOSE_REASON_TEXT[closeReason ?? "scope_finalized"]} · opened{" "}
        {formatTime(openedAt)} · revision {revision} of {revisionCount}
      </span>
    </div>
  );
}
