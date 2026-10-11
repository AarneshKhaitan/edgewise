import type { EpisodeCloseReason, EpisodeState, Mode } from "../api/types";
import { formatTime } from "../lib/format";

/** Close reasons in words. scope_finalized is NOT a resolution: processing ended while the
 * divergence persisted (Wave 3 §3.6), so it must never read like "resolved". */
export const CLOSE_REASON_TEXT: Record<EpisodeCloseReason, string> = {
  below_threshold_three_cycles: "closed: below threshold for three comparable cycles",
  scope_finalized: "closed when processing ended while the divergence persisted (not a resolution)",
};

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
      <span className={`badge ${mode === "replay" ? "badge-notice" : "badge-live"}`}>
        {mode === "replay" ? "Replay — not live" : "Live"}
      </span>
      <span>
        Episode {episodeId}{" "}
        {state === "open" ? "open" : CLOSE_REASON_TEXT[closeReason ?? "scope_finalized"]} · opened{" "}
        {formatTime(openedAt)} · revision {revision} of {revisionCount}
      </span>
    </div>
  );
}
