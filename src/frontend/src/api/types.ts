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
  observed_at: string;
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
  recent_events: { at: string; event: string }[];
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
