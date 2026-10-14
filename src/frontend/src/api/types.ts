// Types for docs/api/openapi.yaml. They are hand-written, so drift is guarded two ways:
// contract-types.test.ts assigns every fixture to its type (tsc fails the build on drift), and
// the backend tests validate the same fixtures against the contract itself.

// B19 (WAVE-04-ACCEPTANCE §8): the live explanation job's operational state. `deferred` and
// `failed` are operational states, never results; `unresolved` is a result, not a fourth category.
export type ExplanationState = "not_requested" | "queued" | "running" | "done" | "failed" | "deferred";
export type Classification =
  | "information_driven"
  | "liquidity_driven"
  | "stale_pricing"
  | "unresolved";

export interface CitedEvidence {
  source_id: string;
  source_ref: string;
  /** The stored item's human title (rev 2.14). */
  title: string | null;
  available_at: string;
}

export interface ExplanationAttribution {
  classification: Classification;
  confidence: number | null;
  narrative: string;
  evidence: CitedEvidence[];
}
export type ScreeningLabel = "experimental";
export type EpisodeState = "open" | "closed";
export type EpisodeCloseReason = "below_threshold_three_cycles" | "scope_finalized";
export type Mode = "live" | "replay";
/** Revision 2.14 row 6: where a session's venue bodies came from. A demo session replays bodies
 * recorded in earlier live sessions; everything derived from it carries `demo`, from the API. */
export type Origin = "live" | "demo";

export interface ResponseMetadata {
  generated_at: string;
  config_version: string;
  derivation_version: string | null;
  identity_version: string | null;
  detector_version: string | null;
  run_id: number | null;
  manifest_ref: string | null;
}

export interface VenuePrice {
  venue: string;
  price: number;
  observed_at: string;
  freshness_seconds: number;
}

export interface DiscrepancySummary {
  id: string;
  event: string;
  outcome: string;
  venues: VenuePrice[];
  divergence: number;
  /** Market time: the qualifying snapshot reached EDGEWISE (rev 2.14). Quote ages use it. */
  observed_at: string;
  /** Decision time: when EDGEWISE made the detector decision (audit, feed order). */
  detected_at: string;
  screening_label: ScreeningLabel;
  threshold_ref: string;
  explanation_state: ExplanationState;
  // B18 (Wave 3 §8.1): the episode binding and the live/replay mode, never inferred by the client.
  episode_id: string;
  episode_revision: number;
  episode_state: EpisodeState;
  episode_close_reason: EpisodeCloseReason | null;
  episode_opened_at: string;
  revision_count: number;
  mode: Mode;
  origin: Origin;
}

export interface DiscrepancyPage {
  metadata: ResponseMetadata;
  items: DiscrepancySummary[];
  next_cursor: string | null;
}

export interface DiscrepancyDetail extends DiscrepancySummary {
  metadata: ResponseMetadata;
  attribution: ExplanationAttribution | null;
}

export type VenueState = "up" | "degraded" | "down" | "unknown";

export interface VenueHealth {
  venue: string;
  state: VenueState;
  last_success_at: string | null;
  rejection_rate: number | null;
  /** Revision 2.14 row 9: the latest status-endpoint probe under 90 s old, between sessions. */
  reachability: VenueReachability | null;
  recent_events: { at: string; event: string }[];
}

export type ProbeFailure = "timeout" | "connect_failure" | "tls_failure" | "http_error" | "transport_failure";

export interface VenueReachability {
  reachable: boolean;
  checked_at: string;
  failure: ProbeFailure | null;
  latency_ms: number | null;
}

export interface FeedsHealth {
  metadata: ResponseMetadata;
  venues: VenueHealth[];
}

export type SessionState = "planned" | "active" | "closing" | "draining" | "sealed" | "failed";

export interface SessionSummary {
  id: string;
  state: SessionState;
  planned_start: string;
  planned_end: string;
  opened_at: string | null;
  closed_at: string | null;
  sealed_at: string | null;
  drain_outcome: "complete" | "incomplete" | null;
  failure_reason: string | null;
  origin: Origin;
}

export interface SessionCounts {
  attempts: number;
  results: number;
  responses: number;
  failed_results: number;
  no_result_at_seal: number | null;
}

export interface SessionPage {
  metadata: ResponseMetadata;
  items: SessionSummary[];
  next_cursor: string | null;
}

export interface SessionDetail {
  metadata: ResponseMetadata;
  session: SessionSummary;
  counts: SessionCounts;
}

export interface Me {
  state: "provisioned" | "pending";
  user_id: string | null;
  display_name: string | null;
  privileged: boolean;
}

export type ErrorCode =
  | "unauthenticated"
  | "forbidden"
  | "not_found"
  | "conflict"
  | "validation_failed"
  | "unknown_filter"
  | "invalid_cursor"
  | "limit_too_large"
  | "not_implemented"
  | "dependency_unavailable";

export interface ErrorEnvelope {
  error: { code: ErrorCode; message: string; request_id: string };
}

// Wave 4 MR-C: runs, analytics and evaluation datasets.
export type BacktestState = "queued" | "running" | "completed" | "partial" | "failed" | "aborted";

export interface BacktestSummary {
  id: string;
  state: BacktestState;
  created_at: string;
  dataset_id: string;
  bound_count: number;
  attempted_count: number;
  unfinished_count: number;
  origin: Origin;
}

export interface BacktestPage {
  metadata: ResponseMetadata;
  items: BacktestSummary[];
  next_cursor: string | null;
}

// OUT-03: an uncomputable figure is unavailable with its reason, never zero. CLV is unavailable
// throughout Wave 4 (revision 2.12, decision 5).
export interface Figure {
  state: "available" | "insufficient" | "unavailable";
  value: number | null;
  numerator: number | null;
  denominator: number;
  reason: string | null;
}

export interface AnalyticsFigures {
  coverage: Figure;
  accuracy: Figure;
  ambiguity: Figure;
  model_unresolved: Figure;
  clv: Figure;
}

export interface BacktestDetail {
  metadata: ResponseMetadata;
  backtest: BacktestSummary;
  failure_reason: string | null;
  analytics: AnalyticsFigures | null;
  /** Rev 2.14: every case with the model's answer. Never a reference label. */
  cases: BacktestCase[];
}

export interface BacktestCase {
  case_id: string;
  event: string;
  explanation_state: ExplanationState;
  outcome: string | null;
  defer_reason: string | null;
  attribution: ExplanationAttribution | null;
}

export interface Analytics {
  metadata: ResponseMetadata;
  figures: AnalyticsFigures;
}

// B21: a case carries every IN-04 field; the discrepancy is its stable key. `ambiguous` is a
// reference value distinct from `unresolved` (EVAL-04), and never an explanation classification.
export type ReferenceLabel = Classification | "ambiguous";

export interface EvalCaseInput {
  discrepancy_id: string;
  reference: ReferenceLabel;
  rationale: string;
  evidence_ref: string;
  labelled_at: string;
  case_version: string;
}

export interface EvalCase extends EvalCaseInput {
  labeller_id: string;
}

export interface EvalDatasetCreate {
  name: string;
  cases: EvalCaseInput[];
}

export interface EvalDataset {
  id: string;
  name: string;
  state: "draft" | "frozen";
  case_count: number;
  created_at: string;
  frozen_at: string | null;
  manifest_digest: string | null;
  origin: Origin;
}

export interface EvalDatasetPage {
  metadata: ResponseMetadata;
  items: EvalDataset[];
  next_cursor: string | null;
}

export interface EvalDatasetDetail {
  metadata: ResponseMetadata;
  dataset: EvalDataset;
  cases: EvalCase[];
}

// Revision 2.14: the dashboard's three writes, each one granted procedure.
export interface BacktestRequest {
  dataset_id: string;
  note?: string | null;
}

export interface EvalDatasetFreeze {
  confirm: true;
  expected_case_count: number;
}

// Revision 2.14 row 5: capture sessions requested from the dashboard and run by the capture worker.
export type CaptureRequestState = "requested" | "running" | "done" | "failed";

export interface CaptureRequestCreate {
  origin: Origin;
  minutes: number;
}

export interface CaptureRequest {
  id: string;
  origin: Origin;
  minutes: number;
  state: CaptureRequestState;
  session_id: string | null;
  failure_reason: string | null;
  requested_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface CaptureRequestList {
  items: CaptureRequest[];
}
