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
    canonical_outcomes {
        bigint id PK,UK
        bigint event_id FK,UK
        text slug UK
        integer ordinal UK
        timestamptz retired_at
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
        bigint id PK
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
        bigint episode_id FK
        integer episode_revision FK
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
    events {
        bigint id PK
        text slug UK
        text description
        timestamptz scheduled_start
        text settlement_basis
        timestamptz created_at
        timestamptz retired_at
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
    venues {
        bigint id PK,UK
        bigint provider_id FK,UK
        text slug UK
        text display_name
        text failure_domain
        text b1_reference
        timestamptz created_at
    }
    events ||--o{ canonical_outcomes : "event_id"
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
    collection_sessions ||--o{ session_derivations : "session_id"
    canonical_outcomes ||--o{ venue_observations : "canonical_outcome_id"
    poll_responses ||--o{ venue_observations : "first_seen_response_id, first_seen_session_id, venue_id"
    venues ||--o{ venue_observations : "venue_id"
    canonical_outcomes ||--o{ venue_outcome_map : "canonical_outcome_id, event_id"
    provider_markets ||--o{ venue_outcome_map : "provider_market_id, event_id"
    provider_markets ||--o{ venue_outcome_map : "provider_market_id, mapping_version"
    providers ||--o{ venues : "provider_id"
```

Views (read models, not tables): `session_capture_counts`, `venue_capture_counts`
