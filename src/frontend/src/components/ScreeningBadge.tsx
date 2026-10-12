import type { ExplanationState, ScreeningLabel } from "../api/types";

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
      <span className="muted">Threshold: {thresholdRef} · Explanation not requested</span>
    </div>
  );
}
