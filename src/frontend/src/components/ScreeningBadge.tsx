import type { ExplanationState, ScreeningLabel } from "../api/types";

// OUT-05: each operational state has its own copy; none of them reads as an analytical result.
export const EXPLANATION_COPY: Record<ExplanationState, string> = {
  not_requested: "Explanation not requested",
  queued: "Explanation queued",
  running: "Explanation in progress",
  done: "Explanation available",
  failed: "Explanation failed — no result was recorded",
  deferred: "Explanation deferred — budget or provider limit, not a result",
};

export function ScreeningBadge({
  label,
  thresholdRef,
  explanationState,
}: {
  label: ScreeningLabel;
  thresholdRef: string;
  explanationState: ExplanationState;
}) {
  return (
    <div className="screening-status">
      <span className="badge badge-notice" data-kind={explanationState}>
        {label === "experimental" ? "Experimental screening" : label}
      </span>
      <span className="muted">
        Threshold: {thresholdRef} · {EXPLANATION_COPY[explanationState]}
      </span>
    </div>
  );
}
