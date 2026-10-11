"""Persisted feed health: append-only events, a bound projection, and the evaluator (Wave 3 §4).

Revision ID: 0016_feed_health
Revises: 0014_b1_venues_fomc_mapping_v1

Developed in parallel with MR-A (0015); integration chains it after 0015 (WAVE-03 §14).

Elapsed time inserts nothing, so a trigger cannot maintain health (§4.1). The evaluator is a
time-aware, idempotent SECURITY DEFINER function: it compares the age of the venue's last
same-session success with the versioned policy, appends an event only on a change (or a
same-state ``policy_change``), and updates the projection in the same transaction. The
application role may EXECUTE it but holds no UPDATE on the projection (path 56).
"""

from alembic import op

revision = "0016_feed_health"
down_revision = "0014_b1_venues_fomc_mapping_v1"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute("""
      CREATE TABLE feed_health_events (
        id          bigserial PRIMARY KEY,
        venue_id    bigint NOT NULL REFERENCES venues(id) ON DELETE RESTRICT,
        session_id  bigint REFERENCES collection_sessions(id) ON DELETE RESTRICT,
        from_state  text,
        to_state    text NOT NULL CHECK (to_state IN ('up','degraded','down','unknown')),
        occurred_at timestamptz NOT NULL,
        reason      text NOT NULL CHECK (reason IN
                      ('first_evaluation','session_boundary_reset','elapsed_time',
                       'success_observed','session_drained','policy_change')),
        policy_ref  text NOT NULL CONSTRAINT fhe_policy_ref_is_id_and_hash
                      CHECK (policy_ref ~ '^[a-z0-9-]+@[0-9a-f]{12}$'),
        UNIQUE (id, venue_id, to_state, policy_ref),
        CHECK (from_state IS NULL OR from_state IN ('up','degraded','down','unknown')),
        CONSTRAINT fhe_real_transition_or_policy_change
          CHECK (from_state IS DISTINCT FROM to_state OR reason = 'policy_change')
      )
    """)
    op.execute("""
      CREATE TABLE feed_health_state (
        venue_id           bigint PRIMARY KEY REFERENCES venues(id) ON DELETE RESTRICT,
        session_id         bigint REFERENCES collection_sessions(id) ON DELETE RESTRICT,
        state              text NOT NULL CHECK (state IN ('up','degraded','down','unknown')),
        since              timestamptz NOT NULL,
        evaluated_at       timestamptz NOT NULL,
        last_success_at    timestamptz,
        policy_ref         text NOT NULL,
        attempts_in_window         int NOT NULL CHECK (attempts_in_window >= 0),
        failures_in_window         int NOT NULL CHECK (failures_in_window >= 0),
        markets_parsed_in_window   int NOT NULL CHECK (markets_parsed_in_window   >= 0),
        markets_rejected_in_window int NOT NULL CHECK (markets_rejected_in_window >= 0),
        rejection_window_seconds   int NOT NULL CHECK (rejection_window_seconds > 0),
        rejection_rate             numeric(6,5)
                                     CHECK (rejection_rate IS NULL
                                            OR (rejection_rate >= 0 AND rejection_rate <= 1)),
        last_event_id      bigint NOT NULL,
        CONSTRAINT fhs_failures_within_attempts CHECK (failures_in_window <= attempts_in_window),
        CONSTRAINT fhs_rejected_within_parsed
          CHECK (markets_rejected_in_window <= markets_parsed_in_window),
        CONSTRAINT fhs_rate_unavailable_iff_nothing_parsed
          CHECK ((markets_parsed_in_window = 0) = (rejection_rate IS NULL)),
        CONSTRAINT fhs_rate_matches_counts
          CHECK (rejection_rate IS NULL
                 OR rejection_rate = round(markets_rejected_in_window::numeric
                                           / markets_parsed_in_window, 5)),
        CONSTRAINT fhs_unknown_without_session CHECK (session_id IS NOT NULL OR state = 'unknown'),
        CONSTRAINT fhs_success_needs_session CHECK (last_success_at IS NULL OR session_id IS NOT NULL),
        CHECK (evaluated_at >= since),
        CONSTRAINT fhs_projection_matches_event
          FOREIGN KEY (last_event_id, venue_id, state, policy_ref)
          REFERENCES feed_health_events (id, venue_id, to_state, policy_ref) ON DELETE RESTRICT
      )
    """)
    op.execute("""
      CREATE FUNCTION forbid_health_event_mutation() RETURNS trigger AS $$
      BEGIN RAISE EXCEPTION 'feed_health_events is append-only' USING ERRCODE = 'restrict_violation'; END $$
      LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER feed_health_events_append_only BEFORE UPDATE OR DELETE ON feed_health_events "
        "FOR EACH ROW EXECUTE FUNCTION forbid_health_event_mutation()"
    )
    for table in ("feed_health_events", "feed_health_state"):
        op.execute(f"REVOKE ALL ON {table} FROM edgewise_app")
        op.execute(f"GRANT SELECT ON {table} TO edgewise_app")
    op.execute("REVOKE ALL ON SEQUENCE feed_health_events_id_seq FROM edgewise_app")
    op.execute("GRANT SELECT ON SEQUENCE feed_health_events_id_seq TO edgewise_app")


def downgrade() -> None:
    op.execute("DROP TABLE feed_health_state")
    op.execute("DROP TRIGGER feed_health_events_append_only ON feed_health_events")
    op.execute("DROP FUNCTION forbid_health_event_mutation()")
    op.execute("DROP TABLE feed_health_events")
