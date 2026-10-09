import type { Classification, JobState } from "../api/types";

export type JobKind =
  | "queued"
  | "running"
  | "supported"
  | "unresolved"
  | "deferred"
  | "failed";

/** One distinct presentation per outcome. The result of a done job is what is shown, not "done". */
export function jobKind(state: JobState, classification: Classification): JobKind {
  if (state === "done") return classification === "supported" ? "supported" : "unresolved";
  return state;
}

const LABELS: Record<JobKind, string> = {
  queued: "Explanation queued",
  running: "Explanation in progress",
  supported: "Cause supported by evidence",
  unresolved: "Unresolved: the evidence could not support a cause",
  deferred: "Deferred: a resource limit was reached",
  failed: "Explanation failed",
};

// `unresolved` is a research finding (the pipeline ran and the evidence fell short), so it is a
// neutral result, not an error. `deferred` is an operational notice and is not `unresolved`.
const TONE: Record<JobKind, "pending" | "result" | "notice" | "error"> = {
  queued: "pending",
  running: "pending",
  supported: "result",
  unresolved: "result",
  deferred: "notice",
  failed: "error",
};

export function JobBadge({ state, classification }: { state: JobState; classification: Classification }) {
  const kind = jobKind(state, classification);
  return (
    <span className={`badge badge-${TONE[kind]}`} data-kind={kind} data-tone={TONE[kind]}>
      {LABELS[kind]}
    </span>
  );
}
