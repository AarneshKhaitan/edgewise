# Entity-relationship diagram

Generated from the migrated schema by `app/models/erd.py`; **do not edit by hand**. A test
(`tests/meta/test_erd_matches_schema.py`) regenerates it from a freshly migrated database and fails
if this file differs, so it always describes the schema at the latest migration.

Regenerate, from `src/backend`, against a scratch database migrated to head:

```
python -m app.models.erd --database-url postgresql://... > ../../docs/design/ERD.md
```

`PK` primary key, `FK` foreign key, `UK` unique. Generated columns are marked `generated`. Each
relationship is labelled with the referencing columns; a composite key is the mechanism that
makes a rule structural (for example `is_ok` ties a response to a *successful* result).
`alembic_version` is Alembic's own bookkeeping and is omitted.

```mermaid
erDiagram
    analysts {
        bigint id PK
        text analyst_kind
        text system_key UK
        text clerk_user_id UK
        text state
        boolean is_privileged
        timestamptz created_at
        timestamptz activated_at
    }
    backtest_results {
        bigint run_id PK,FK
        text metric PK
        bigint epoch FK
        numeric_18,6 numerator
        numeric_18,6 denominator
        numeric_18,6 value
        text method_version
        timestamptz computed_at
    }
    backtest_runs {
        bigint id PK,UK
        bigint requested_by FK
        bigint dataset_id FK,UK
        boolean dataset_frozen FK
        text state
        boolean is_completed UK "generated"
        boolean is_terminal "generated"
        boolean disposable
        timestamptz requested_at
        timestamptz cutoff_at UK
        timestamptz settled_at
        text detector_method
        text threshold_ref
        text metric_method
        text note
        text failure_reason
    }
    budget_daily_usage {
        text budget_ref PK,FK
        date utc_date PK
        integer calls_cap
        integer calls_used
        timestamptz created_at
    }
    budget_ledger {
        text budget_ref PK,UK
        text scope UK
        bigint account_id FK
        numeric_12,4 cap_cents
        numeric_12,4 reserved_cents
        numeric_12,4 spent_cents
        integer daily_calls_cap
        text fault_state
        timestamptz updated_at
    }
    budget_reservation_settlements {
        bigint reservation_id PK,FK
        numeric_12,4 amount_cents FK
        bigint job_id FK
        integer attempt_no FK
        text disposition
        numeric_12,4 provider_reported_cents FK
        numeric_12,4 ledger_charge_cents
        text note
        timestamptz settled_at
    }
    budget_reservations {
        bigint id PK,UK
        bigint job_id FK,UK
        integer attempt_no FK,UK
        text system_budget_ref FK
        text account_budget_ref FK
        text system_scope FK "generated"
        text account_scope FK "generated"
        numeric_12,4 amount_cents FK,UK
        timestamptz reserved_at
        timestamptz expires_at
    }
    canonical_outcomes {
        bigint id PK,UK
        bigint event_id FK,UK
        text slug UK
        integer ordinal UK
        timestamptz retired_at
    }
    capture_requests {
        bigint id PK
        bigint requested_by FK
        text origin
        integer minutes
        text state
        bigint session_id FK,UK
        text failure_reason
        timestamptz requested_at
        timestamptz started_at
        timestamptz finished_at
    }
    collection_sessions {
        bigint id PK,UK
        text state
        text drain_outcome
        boolean is_sealed UK "generated"
        timestamptz planned_start
        timestamptz planned_end
        timestamptz opened_at
        timestamptz closed_at
        timestamptz sealed_at
        text failure_reason
        timestamptz created_at
        text origin
    }
    derived_quotes {
        bigint market_snapshot_id PK,FK
        bigint canonical_outcome_id PK,FK
        numeric_18,12 raw_implied
        numeric_18,12 overround
        numeric_18,12 implied_probability
        integer transform_version FK
        bigint derivation_id FK
    }
    detector_checkpoints {
        bigint scope_id PK,FK
        bigint last_seq
        bigint epoch
        timestamptz updated_at
    }
    detector_input_quotes {
        bigint scope_id PK,FK
        bigint seq PK,FK
        bigint venue_id PK,FK
        bigint market_snapshot_id FK
        bigint canonical_outcome_id PK,FK
        numeric_18,12 implied_probability
        timestamptz provider_ts
        timestamptz received_ts
    }
    detector_inputs {
        bigint scope_id PK,FK,UK
        bigint seq PK
        bigint market_snapshot_id FK,UK
        bigint derivation_id FK
        text decision
        text decision_reason
        timestamptz claimed_at
    }
    detector_scope_finalizations {
        bigint scope_id PK,FK
        timestamptz finalized_at
        bigint last_seq_at_finalize
        integer episodes_closed
    }
    detector_scopes {
        bigint id PK,UK
        text scope_key
        bigint derivation_id FK,UK
        bigint run_id
        boolean is_live UK "generated"
        timestamptz created_at
    }
    discrepancies {
        bigint id PK,UK
        bigint scope_id FK,UK
        bigint seq FK,UK
        bigint event_id FK
        bigint canonical_outcome_id FK
        numeric_18,12 statistic
        text detector_method
        text threshold_ref
        text screening_label
        timestamptz detected_at
        boolean is_live FK
        bigint episode_id FK,UK
        integer episode_revision FK,UK
        timestamptz observed_at
    }
    discrepancy_quotes {
        bigint discrepancy_id PK,FK
        bigint venue_id PK,FK
        bigint market_snapshot_id FK
        bigint canonical_outcome_id FK
        numeric_18,12 implied_probability
        timestamptz provider_ts
        timestamptz received_ts
    }
    episode_revisions {
        bigint episode_id PK,FK
        integer revision PK
        timestamptz created_at
        bigint created_seq
        text reason
        text policy_ref
        numeric_18,12 statistic
    }
    episodes {
        bigint id PK,UK
        bigint scope_id FK,UK
        bigint event_id FK
        bigint canonical_outcome_id FK
        boolean is_live FK
        text state
        timestamptz opened_at
        bigint opened_seq
        timestamptz closed_at
        bigint closed_seq
        text close_reason
        integer consecutive_below
        text threshold_ref
        text screening_label
    }
    eval_cases {
        bigint dataset_id PK,FK,UK
        text case_key PK
        bigint discrepancy_id FK,UK
        text reference
        text rationale
        text evidence_ref
        timestamptz labelled_at
        bigint labeller_id FK
        text case_version
        bigint episode_id FK,UK
        integer episode_revision FK,UK
    }
    eval_datasets {
        bigint id PK,UK
        text slug UK
        text state
        boolean is_frozen UK "generated"
        bigint created_by FK
        timestamptz created_at
        timestamptz frozen_at
        bytea manifest_sha256
        text case_method
    }
    events {
        bigint id PK
        text slug UK
        text description
        timestamptz scheduled_start
        text settlement_basis
        timestamptz created_at
        timestamptz retired_at
    }
    evidence_items {
        bigint id PK,UK
        text source_id UK
        text source_ref UK
        timestamptz published_at
        timestamptz first_observed_at
        timestamptz available_at UK "generated"
        text title
        bytea body_sha256
        text payload_ref
    }
    evidence_snapshot_items {
        bigint snapshot_id PK,FK
        bigint evidence_item_id PK,FK
        timestamptz cutoff_at FK
        timestamptz available_at FK
    }
    evidence_snapshots {
        bigint id PK,UK
        timestamptz cutoff_at UK
        timestamptz built_at
        timestamptz bound_at
        boolean is_bound UK "generated"
        integer item_count
        text query_ref
    }
    explanation_attempt_results {
        bigint job_id PK,FK,UK
        integer attempt_no PK,FK,UK
        timestamptz finished_at
        integer latency_ms
        text outcome
        bytea response_sha256 FK
        boolean is_ok UK "generated"
        text stop_reason
        integer input_tokens
        integer output_tokens
        integer reasoning_tokens
        text price_ref FK
        numeric_12,4 input_cents_per_mtok FK
        numeric_12,4 output_cents_per_mtok FK
        integer max_tokens FK
        numeric_12,4 reserved_cents FK
        numeric_12,4 provider_reported_cents UK
        boolean exceeds_bound "generated"
    }
    explanation_attempts {
        bigint job_id PK,FK,UK
        integer attempt_no PK,UK
        text stage
        timestamptz started_at
        text provider FK
        text model_id FK
        text deployment_id
        text schema_ref
        text prompt_ref
        bytea request_sha256
        text price_ref FK,UK
        numeric_12,4 input_cents_per_mtok FK,UK
        numeric_12,4 output_cents_per_mtok FK,UK
        bytea packet_sha256 FK
        text tokenizer_ref FK
        integer input_tokens_counted FK
        integer input_margin_tokens
        integer max_tokens UK
        numeric_12,4 reserved_cents UK
    }
    explanation_evidence {
        bigint job_id PK,FK,UK
        bigint evidence_snapshot_id FK
        bigint evidence_item_id PK,FK
        timestamptz available_at FK
        timestamptz cutoff_at FK
        integer cited_ordinal UK
        text quoted_span
    }
    explanation_job_evidence {
        bigint job_id PK,FK,UK
        bigint evidence_snapshot_id FK,UK
        timestamptz cutoff_at FK
        timestamptz bound_at
        bytea packet_sha256 FK,UK
        boolean is_bound FK
    }
    explanation_job_transitions {
        text from_state PK
        text to_state PK
    }
    explanation_jobs {
        bigint id PK,UK
        bigint episode_id FK
        integer episode_revision FK
        bigint requested_by FK
        bigint run_id FK,UK
        timestamptz run_cutoff_at FK
        bigint epoch FK
        boolean is_live "generated"
        text state
        boolean is_done UK "generated"
        boolean is_terminal "generated"
        integer retry_count
        text defer_reason
        timestamptz cutoff_at UK
        text system_budget_ref FK
        text account_budget_ref FK
        text system_scope FK "generated"
        text account_scope FK "generated"
        text prompt_ref
        text model_ref
        text schema_ref
        timestamptz created_at
        timestamptz settled_at
    }
    explanation_request_packets {
        bytea packet_sha256 PK,UK
        text payload_ref UK "generated"
        integer canonical_bytes UK
        text tokenizer_ref UK
        integer token_count UK
        text prompt_ref
        text schema_ref
        text model_ref
        timestamptz counted_at
    }
    explanations {
        bigint job_id PK,FK,UK
        boolean is_done FK
        integer attempt_no FK
        boolean is_ok FK
        text classification
        numeric_5,4 confidence
        text narrative
        bigint evidence_snapshot_id FK,UK
        integer citation_count
        timestamptz committed_at
    }
    feed_health_events {
        bigint id PK,UK
        bigint venue_id FK,UK
        bigint session_id FK
        text from_state
        text to_state UK
        timestamptz occurred_at
        text reason
        text policy_ref UK
    }
    feed_health_state {
        bigint venue_id PK,FK
        bigint session_id FK
        text state FK
        timestamptz since
        timestamptz evaluated_at
        timestamptz last_success_at
        text policy_ref FK
        integer attempts_in_window
        integer failures_in_window
        integer markets_parsed_in_window
        integer markets_rejected_in_window
        integer rejection_window_seconds
        numeric_6,5 rejection_rate
        bigint last_event_id FK
    }
    llm_prices {
        text price_ref PK,UK
        text provider UK
        text model_id UK
        numeric_12,4 input_cents_per_mtok UK
        numeric_12,4 output_cents_per_mtok UK
        timestamptz recorded_at
        text source
    }
    llm_response_artifacts {
        bytea response_sha256 PK
        text payload_ref UK "generated"
        integer byte_length
        integer http_status
        timestamptz received_at
    }
    market_derivations {
        bigint derivation_id PK,FK,UK
        bigint poll_response_id PK,FK,UK
        bigint provider_market_id PK,FK,UK
        text provider_market_key FK
        bigint venue_id FK
        text status
        text exclusion_reason
        timestamptz processed_at
        boolean is_derived UK "generated"
        boolean is_resp_derived FK
    }
    market_snapshots {
        bigint id PK,UK
        bigint derivation_id FK,UK
        bigint session_id FK
        bigint poll_response_id FK,UK
        bigint provider_market_id FK,UK
        bigint venue_id FK,UK
        text provider_market_key FK,UK
        bigint event_id FK,UK
        integer mapping_version FK
        integer transform_version FK,UK
        boolean is_derived FK
        timestamptz received_ts
        timestamptz provider_ts
        boolean has_provider_ts "generated"
        timestamptz provider_ts_or_epoch "generated"
        text ordering_basis
        text outcome_set_state
        text exclusion_reason
    }
    outcome_quotes {
        bigint market_snapshot_id PK,FK
        bigint canonical_outcome_id PK,FK
        bigint venue_observation_id FK
        bigint venue_id FK
        text provider_market_key FK
        bigint provider_market_id FK
        text provider_outcome_key FK
        bigint event_id FK
    }
    poll_attempt_results {
        bigint attempt_id PK,FK,UK
        bigint session_id FK,UK
        text outcome
        timestamptz completed_at
        integer http_status
        text error_class
        boolean is_ok UK "generated"
        jsonb response_headers
        bytea response_sha256
        text response_payload_ref
        text response_content_encoding
    }
    poll_attempts {
        bigint id PK,UK
        bigint session_id FK,UK
        bigint provider_id FK
        timestamptz requested_at
        bytea request_digest
        bigint venue_id FK,UK
    }
    poll_responses {
        bigint id PK,UK
        bigint attempt_id FK,UK
        bigint session_id FK,UK
        boolean is_ok FK
        timestamptz received_at
        bytea body_sha256
        text payload_ref
        text content_encoding
        bigint venue_id FK,UK
    }
    provider_markets {
        bigint id PK,UK
        bigint venue_id FK,UK
        text provider_market_key UK
        bigint event_id FK,UK
        integer mapping_version UK
        text mapping_state
        text ambiguity_reason
    }
    providers {
        bigint id PK
        text slug UK
        text display_name
        text domain
        timestamptz created_at
    }
    quote_confirmations {
        bigint id PK
        bigint derivation_id FK
        bigint session_id FK
        bigint market_snapshot_id FK,UK
        bigint canonical_outcome_id FK,UK
        bigint poll_response_id FK
        timestamptz confirmed_at
        boolean value_changed
    }
    response_derivations {
        bigint derivation_id PK,FK,UK
        bigint session_id FK
        bigint poll_response_id PK,FK,UK
        text status
        text exclusion_reason
        timestamptz processed_at
        boolean is_derived UK "generated"
    }
    response_markets {
        bigint derivation_id PK,FK
        bigint poll_response_id PK,FK
        text provider_market_key PK
        bigint venue_id FK
        integer parser_version
        timestamptz enumerated_at
        boolean is_resp_derived FK
    }
    run_case_inputs {
        bigint run_id PK,FK,UK
        bigint dataset_id FK
        text case_key PK,FK,UK
        bigint evidence_snapshot_id FK,UK
        timestamptz cutoff_at FK
        timestamptz run_cutoff_at FK
        bigint explanation_job_id FK,UK
        bigint epoch FK
        timestamptz bound_at
    }
    run_case_results {
        bigint run_id PK,FK
        text case_key PK,FK
        bigint explanation_job_id FK
        bigint evidence_snapshot_id FK
        bigint epoch FK
        text outcome_class
        timestamptz computed_at
    }
    run_input_manifests {
        bigint run_id PK,FK,UK
        boolean is_final UK
        timestamptz frozen_at
        bytea manifest_sha256
    }
    run_input_sessions {
        bigint run_id PK,FK
        bigint session_id PK,FK
        bigint derivation_id PK,FK
        integer transform_version FK
        boolean is_sealed FK
        boolean is_complete FK
    }
    run_leases {
        bigint run_id PK,FK
        bigint epoch PK
        text owner_label
        bytea capability_sha256
        timestamptz acquired_at
        timestamptz expires_at
        timestamptz superseded_at
    }
    session_derivations {
        bigint id PK,UK
        bigint session_id FK,UK
        integer derivation_version UK
        text mode
        integer mapping_version
        integer transform_version UK
        integer identity_version
        text state
        timestamptz started_at
        timestamptz settled_at
        text abandon_reason
        boolean is_complete UK "generated"
    }
    venue_observations {
        bigint id PK,UK
        bigint venue_id FK,UK
        text provider_market_key UK
        bigint canonical_outcome_id FK,UK
        text provider_outcome_key
        timestamptz provider_ts
        text price_format
        numeric_18,6 decimal_odds
        numeric_18,6 bid
        numeric_18,6 ask
        numeric_18,6 last
        numeric_24,6 volume
        numeric_24,6 depth
        bytea quote_digest
        integer identity_version UK
        bytea observation_identity UK
        bigint first_seen_response_id FK
        timestamptz first_seen_at
        bigint first_seen_session_id FK
    }
    venue_outcome_map {
        bigint id PK
        bigint provider_market_id FK,UK
        text provider_outcome_key UK
        bigint canonical_outcome_id FK,UK
        bigint event_id FK
        integer mapping_version FK
    }
    venue_probes {
        bigint id PK
        bigint venue_id FK
        timestamptz checked_at
        boolean reachable
        integer http_status
        text failure
        integer latency_ms
    }
    venues {
        bigint id PK,UK
        bigint provider_id FK,UK
        text slug UK
        text display_name
        text failure_domain
        text b1_reference
        timestamptz created_at
    }
    run_leases ||--o{ backtest_results : "run_id, epoch"
    analysts ||--o{ backtest_runs : "requested_by"
    eval_datasets ||--o{ backtest_runs : "dataset_id, dataset_frozen"
    budget_ledger ||--o{ budget_daily_usage : "budget_ref"
    analysts ||--o{ budget_ledger : "account_id"
    budget_ledger ||--o{ budget_reservations : "account_budget_ref, account_scope"
    budget_ledger ||--o{ budget_reservations : "system_budget_ref, system_scope"
    explanation_attempts ||--o{ budget_reservations : "job_id, attempt_no, amount_cents"
    budget_reservations ||--o{ budget_reservation_settlements : "reservation_id, amount_cents"
    explanation_attempt_results ||--o{ budget_reservation_settlements : "job_id, attempt_no, provider_reported_cents"
    events ||--o{ canonical_outcomes : "event_id"
    analysts ||--o{ capture_requests : "requested_by"
    collection_sessions ||--o{ capture_requests : "session_id"
    market_snapshots ||--o{ derived_quotes : "market_snapshot_id, derivation_id, transform_version"
    outcome_quotes ||--o{ derived_quotes : "market_snapshot_id, canonical_outcome_id"
    detector_scopes ||--o{ detector_checkpoints : "scope_id"
    derived_quotes ||--o{ detector_input_quotes : "market_snapshot_id, canonical_outcome_id"
    detector_inputs ||--o{ detector_input_quotes : "scope_id, seq"
    market_snapshots ||--o{ detector_input_quotes : "market_snapshot_id, venue_id"
    detector_scopes ||--o{ detector_inputs : "scope_id, derivation_id"
    market_snapshots ||--o{ detector_inputs : "market_snapshot_id, derivation_id"
    detector_scopes ||--o{ detector_scope_finalizations : "scope_id"
    session_derivations ||--o{ detector_scopes : "derivation_id"
    canonical_outcomes ||--o{ discrepancies : "canonical_outcome_id"
    detector_inputs ||--o{ discrepancies : "scope_id, seq"
    detector_scopes ||--o{ discrepancies : "scope_id, is_live"
    episode_revisions ||--o{ discrepancies : "episode_id, episode_revision"
    episodes ||--o{ discrepancies : "episode_id, scope_id"
    events ||--o{ discrepancies : "event_id"
    derived_quotes ||--o{ discrepancy_quotes : "market_snapshot_id, canonical_outcome_id"
    discrepancies ||--o{ discrepancy_quotes : "discrepancy_id"
    market_snapshots ||--o{ discrepancy_quotes : "market_snapshot_id, venue_id"
    episodes ||--o{ episode_revisions : "episode_id"
    canonical_outcomes ||--o{ episodes : "canonical_outcome_id"
    canonical_outcomes ||--o{ episodes : "canonical_outcome_id, event_id"
    detector_scopes ||--o{ episodes : "scope_id"
    detector_scopes ||--o{ episodes : "scope_id, is_live"
    events ||--o{ episodes : "event_id"
    analysts ||--o{ eval_cases : "labeller_id"
    discrepancies ||--o{ eval_cases : "discrepancy_id"
    discrepancies ||--o{ eval_cases : "discrepancy_id, episode_id, episode_revision"
    eval_datasets ||--o{ eval_cases : "dataset_id"
    analysts ||--o{ eval_datasets : "created_by"
    evidence_items ||--o{ evidence_snapshot_items : "evidence_item_id, available_at"
    evidence_snapshots ||--o{ evidence_snapshot_items : "snapshot_id, cutoff_at"
    explanation_attempts ||--o{ explanation_attempt_results : "job_id, attempt_no"
    explanation_attempts ||--o{ explanation_attempt_results : "job_id, attempt_no, input_cents_per_mtok, output_cents_per_mtok"
    explanation_attempts ||--o{ explanation_attempt_results : "job_id, attempt_no, max_tokens, reserved_cents"
    explanation_attempts ||--o{ explanation_attempt_results : "job_id, attempt_no, price_ref"
    llm_response_artifacts ||--o{ explanation_attempt_results : "response_sha256"
    explanation_job_evidence ||--o{ explanation_attempts : "job_id, packet_sha256"
    explanation_jobs ||--o{ explanation_attempts : "job_id"
    explanation_request_packets ||--o{ explanation_attempts : "packet_sha256, tokenizer_ref, input_tokens_counted"
    llm_prices ||--o{ explanation_attempts : "price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok"
    evidence_items ||--o{ explanation_evidence : "evidence_item_id, available_at"
    evidence_snapshot_items ||--o{ explanation_evidence : "evidence_snapshot_id, evidence_item_id"
    explanation_jobs ||--o{ explanation_evidence : "job_id, cutoff_at"
    explanations ||--o{ explanation_evidence : "job_id, evidence_snapshot_id"
    evidence_snapshots ||--o{ explanation_job_evidence : "evidence_snapshot_id, cutoff_at"
    evidence_snapshots ||--o{ explanation_job_evidence : "evidence_snapshot_id, is_bound"
    explanation_jobs ||--o{ explanation_job_evidence : "job_id"
    explanation_jobs ||--o{ explanation_job_evidence : "job_id, cutoff_at"
    explanation_request_packets ||--o{ explanation_job_evidence : "packet_sha256"
    analysts ||--o{ explanation_jobs : "requested_by"
    backtest_runs ||--o{ explanation_jobs : "run_id, run_cutoff_at"
    budget_ledger ||--o{ explanation_jobs : "account_budget_ref, account_scope"
    budget_ledger ||--o{ explanation_jobs : "system_budget_ref, system_scope"
    episode_revisions ||--o{ explanation_jobs : "episode_id, episode_revision"
    run_leases ||--o{ explanation_jobs : "run_id, epoch"
    explanation_attempt_results ||--o{ explanations : "job_id, attempt_no, is_ok"
    explanation_job_evidence ||--o{ explanations : "job_id, evidence_snapshot_id"
    explanation_jobs ||--o{ explanations : "job_id, is_done"
    collection_sessions ||--o{ feed_health_events : "session_id"
    venues ||--o{ feed_health_events : "venue_id"
    collection_sessions ||--o{ feed_health_state : "session_id"
    feed_health_events ||--o{ feed_health_state : "last_event_id, venue_id, state, policy_ref"
    venues ||--o{ feed_health_state : "venue_id"
    poll_responses ||--o{ market_derivations : "poll_response_id, venue_id"
    provider_markets ||--o{ market_derivations : "provider_market_id, venue_id"
    provider_markets ||--o{ market_derivations : "provider_market_id, venue_id, provider_market_key"
    response_derivations ||--o{ market_derivations : "derivation_id, poll_response_id, is_resp_derived"
    response_markets ||--o{ market_derivations : "derivation_id, poll_response_id, provider_market_key"
    market_derivations ||--o{ market_snapshots : "derivation_id, poll_response_id, provider_market_id, is_derived"
    poll_responses ||--o{ market_snapshots : "poll_response_id, session_id"
    poll_responses ||--o{ market_snapshots : "poll_response_id, venue_id"
    provider_markets ||--o{ market_snapshots : "provider_market_id, event_id"
    provider_markets ||--o{ market_snapshots : "provider_market_id, mapping_version"
    provider_markets ||--o{ market_snapshots : "provider_market_id, venue_id, provider_market_key"
    session_derivations ||--o{ market_snapshots : "derivation_id, session_id"
    session_derivations ||--o{ market_snapshots : "derivation_id, transform_version"
    canonical_outcomes ||--o{ outcome_quotes : "canonical_outcome_id, event_id"
    market_snapshots ||--o{ outcome_quotes : "market_snapshot_id, event_id"
    market_snapshots ||--o{ outcome_quotes : "market_snapshot_id, provider_market_id"
    market_snapshots ||--o{ outcome_quotes : "market_snapshot_id, venue_id, provider_market_key"
    venue_observations ||--o{ outcome_quotes : "venue_observation_id, venue_id, provider_market_key, canonical_outcome_id"
    venue_outcome_map ||--o{ outcome_quotes : "provider_market_id, provider_outcome_key, canonical_outcome_id"
    poll_attempts ||--o{ poll_attempt_results : "attempt_id"
    poll_attempts ||--o{ poll_attempt_results : "attempt_id, session_id"
    collection_sessions ||--o{ poll_attempts : "session_id"
    providers ||--o{ poll_attempts : "provider_id"
    venues ||--o{ poll_attempts : "venue_id"
    venues ||--o{ poll_attempts : "venue_id, provider_id"
    poll_attempt_results ||--o{ poll_responses : "attempt_id, session_id, is_ok"
    poll_attempts ||--o{ poll_responses : "attempt_id, session_id, venue_id"
    poll_attempts ||--o{ poll_responses : "attempt_id, venue_id"
    events ||--o{ provider_markets : "event_id"
    venues ||--o{ provider_markets : "venue_id"
    market_snapshots ||--o{ quote_confirmations : "market_snapshot_id, derivation_id"
    market_snapshots ||--o{ quote_confirmations : "market_snapshot_id, poll_response_id"
    outcome_quotes ||--o{ quote_confirmations : "market_snapshot_id, canonical_outcome_id"
    session_derivations ||--o{ quote_confirmations : "derivation_id, session_id"
    poll_responses ||--o{ response_derivations : "poll_response_id, session_id"
    session_derivations ||--o{ response_derivations : "derivation_id, session_id"
    poll_responses ||--o{ response_markets : "poll_response_id, venue_id"
    response_derivations ||--o{ response_markets : "derivation_id, poll_response_id, is_resp_derived"
    backtest_runs ||--o{ run_case_inputs : "run_id, dataset_id"
    backtest_runs ||--o{ run_case_inputs : "run_id, run_cutoff_at"
    eval_cases ||--o{ run_case_inputs : "dataset_id, case_key"
    evidence_snapshots ||--o{ run_case_inputs : "evidence_snapshot_id, cutoff_at"
    explanation_job_evidence ||--o{ run_case_inputs : "explanation_job_id, evidence_snapshot_id"
    explanation_jobs ||--o{ run_case_inputs : "explanation_job_id, run_id"
    run_leases ||--o{ run_case_inputs : "run_id, epoch"
    run_case_inputs ||--o{ run_case_results : "run_id, case_key, explanation_job_id, evidence_snapshot_id"
    run_leases ||--o{ run_case_results : "run_id, epoch"
    backtest_runs ||--o{ run_input_manifests : "run_id"
    collection_sessions ||--o{ run_input_sessions : "session_id, is_sealed"
    run_input_manifests ||--o{ run_input_sessions : "run_id"
    session_derivations ||--o{ run_input_sessions : "derivation_id, is_complete"
    session_derivations ||--o{ run_input_sessions : "derivation_id, session_id"
    session_derivations ||--o{ run_input_sessions : "derivation_id, transform_version"
    backtest_runs ||--o{ run_leases : "run_id"
    collection_sessions ||--o{ session_derivations : "session_id"
    canonical_outcomes ||--o{ venue_observations : "canonical_outcome_id"
    poll_responses ||--o{ venue_observations : "first_seen_response_id, first_seen_session_id, venue_id"
    venues ||--o{ venue_observations : "venue_id"
    canonical_outcomes ||--o{ venue_outcome_map : "canonical_outcome_id, event_id"
    provider_markets ||--o{ venue_outcome_map : "provider_market_id, event_id"
    provider_markets ||--o{ venue_outcome_map : "provider_market_id, mapping_version"
    venues ||--o{ venue_probes : "venue_id"
    providers ||--o{ venues : "provider_id"
```

Views (read models, not tables): `session_capture_counts`, `venue_capture_counts`
