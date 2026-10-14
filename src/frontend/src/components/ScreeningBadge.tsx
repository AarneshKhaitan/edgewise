import type { ExplanationState, ScreeningLabel } from "../api/types";
import { Badge } from "./ui/badge";

// OUT-05: each operational state has its own copy; none of them reads as an analytical result.
export const EXPLANATION_COPY: Record<ExplanationState, string> = {
  not_requested: "Explanation not requested",
  queued: "Explanation queued",
  running: "Explanation in progress",
  done: "Explanation available",
  failed: "Explanation failed — no result was recorded",
  deferred: "Explanation deferred — budget or provider limit, not a result",
};

/** What kind of state each one is, for styling: waiting, settled-with-result, or operational stop. */
export const EXPLANATION_TONE: Record<ExplanationState, "idle" | "pending" | "result" | "stopped"> = {
  not_requested: "idle",
  queued: "pending",
  running: "pending",
  done: "result",
  failed: "stopped",
  deferred: "stopped",
};

/** The experimental-screening label (B9/B15). It is shown on every discrepancy, everywhere. */
export function ExperimentalLabel({ label }: { label: ScreeningLabel }) {
  return (
    <Badge variant="caution" title="Provisional screening against a fixed threshold; not calibrated">
      {label === "experimental" ? "Experimental screening" : label}
    </Badge>
  );
}

/** The explanation job's state as a compact chip. `data-kind` is the machine state. */
export function ExplanationChip({ state, withCopy = true }: { state: ExplanationState; withCopy?: boolean }) {
  return (
    <span className={`chip chip-${EXPLANATION_TONE[state]}`} data-kind={state}>
      <span className="chip-dot" aria-hidden="true" />
      {withCopy ? EXPLANATION_COPY[state] : state.replace("_", " ")}
    </span>
  );
}

/**
 * The screening line: label, the threshold it was screened against, and the explanation state.
 * `showExplanation=false` where a fuller explanation panel already states it (the report), so the
 * copy is said once on a page.
 */
export function ScreeningBadge({
  label,
  thresholdRef,
  explanationState,
  showExplanation = true,
}: {
  label: ScreeningLabel;
  thresholdRef: string;
  explanationState: ExplanationState;
  showExplanation?: boolean;
}) {
  return (
    <div className="screening-status">
      <Badge variant="caution" data-kind={explanationState}>
        {label === "experimental" ? "Experimental screening" : label}
      </Badge>
      <span className="muted">
        <ThresholdRef value={thresholdRef} />
        {showExplanation && ` · ${EXPLANATION_COPY[explanationState]}`}
      </span>
    </div>
  );
}

/** A demonstration or provisional threshold is said so on screen, never passed off as approved. */
export const isDemoThreshold = (ref: string): boolean => /demo|provisional/i.test(ref);

export function ThresholdRef({ value }: { value: string }) {
  return (
    <>
      Threshold: <span className="mono">{value}</span>
      {isDemoThreshold(value) && (
        <Badge variant="muted" className="threshold-tag" data-testid="demo-threshold">
          Demo threshold
        </Badge>
      )}
    </>
  );
}
