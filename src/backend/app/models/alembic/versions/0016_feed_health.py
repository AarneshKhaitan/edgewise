"""Persisted feed health: append-only events, a bound projection, and the evaluator (Wave 3 §4).

Revision ID: 0016_feed_health
Revises: 0015_episodes_and_finalization

Developed in parallel with MR-A and chained after its 0015 at integration (WAVE-03 §14).

Elapsed time inserts nothing, so a trigger cannot maintain health (§4.1). The evaluator is a
time-aware, idempotent SECURITY DEFINER function: it compares the age of the venue's last
same-session success with the versioned policy, appends an event only on a change (or a
same-state ``policy_change``), and updates the projection in the same transaction. The
application role may EXECUTE it but holds no UPDATE on the projection (path 56).
"""

from alembic import op

revision = "0016_feed_health"
down_revision = "0015_episodes_and_finalization"
branch_labels = None
depends_on = None

HEALTH_LOCK_BASE = 7265000302000  # + venue id: one evaluator per venue at a time (path 63)

EVALUATOR = r"""
CREATE FUNCTION evaluate_feed_health(
  p_venue bigint, p_at timestamptz, p_freshness int, p_deadline int, p_window int,
  p_policy_ref text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $fn$
DECLARE
  prev feed_health_state%ROWTYPE;
  have_prev boolean;
  sess_id bigint;
  sess_state text;
  sess_sealed_at timestamptz;
  live boolean := false;
  bound_changed boolean;
  cur_state text;
  last_ok timestamptz;
  new_state text;
  why text;
  age double precision;
  event_id bigint;
  since_at timestamptz;
  window_start timestamptz := p_at - make_interval(secs => p_window);
  att int := 0;
  fail int := 0;
  parsed int := 0;
  rejected int := 0;
  rate numeric(6,5);
BEGIN
  IF p_policy_ref !~ '^[a-z0-9-]+@[0-9a-f]{12}$' THEN
    RAISE EXCEPTION 'policy_ref must be <policy_id>@<12 hex>' USING ERRCODE = 'check_violation';
  END IF;
  IF p_freshness <= 0 OR p_deadline < p_freshness OR p_window <= 0 THEN
    RAISE EXCEPTION 'invalid health policy values' USING ERRCODE = 'check_violation';
  END IF;
  -- Path 63: one evaluation per venue at a time, including the very first (no row to lock yet).
  PERFORM pg_advisory_xact_lock(__LOCK_BASE__ + p_venue);
  SELECT * INTO prev FROM feed_health_state WHERE venue_id = p_venue FOR UPDATE;
  have_prev := FOUND;
  -- Health history never runs backwards: an evaluation older than the projection is a no-op.
  IF have_prev AND p_at < prev.evaluated_at THEN
    RETURN prev.state;
  END IF;

  -- The bound session: the latest one opened by p_at. Live until it seals (or fails).
  SELECT id, state, sealed_at INTO sess_id, sess_state, sess_sealed_at
    FROM collection_sessions
   WHERE opened_at IS NOT NULL AND opened_at <= p_at
   ORDER BY opened_at DESC, id DESC LIMIT 1;
  IF sess_id IS NOT NULL THEN
    live := sess_state <> 'failed' AND (sess_sealed_at IS NULL OR sess_sealed_at > p_at);
  END IF;

  cur_state := CASE WHEN have_prev THEN prev.state END;
  since_at := CASE WHEN have_prev THEN prev.since END;
  event_id := CASE WHEN have_prev THEN prev.last_event_id END;
  bound_changed := have_prev AND prev.session_id IS DISTINCT FROM sess_id;

  -- §4.4/§4.5: a new binding starts unknown, and the reset is persisted with the new session
  -- below (the latch fix) so the next evaluation does not reset again.
  IF bound_changed AND cur_state <> 'unknown' THEN
    INSERT INTO feed_health_events (venue_id, session_id, from_state, to_state, occurred_at, reason, policy_ref)
    VALUES (p_venue, sess_id, cur_state, 'unknown', p_at, 'session_boundary_reset', p_policy_ref)
    RETURNING id INTO event_id;
    cur_state := 'unknown';
    since_at := p_at;
  END IF;

  -- §4.5 H-10: a success counts only inside the session it belongs to.
  IF sess_id IS NOT NULL THEN
    SELECT max(received_at) INTO last_ok FROM poll_responses
     WHERE venue_id = p_venue AND session_id = sess_id AND received_at <= p_at;
  END IF;

  IF sess_id IS NULL OR NOT live OR last_ok IS NULL THEN
    new_state := 'unknown';
  ELSE
    age := extract(epoch FROM (p_at - last_ok));
    new_state := CASE
      WHEN age <= p_freshness THEN 'up'
      WHEN age <= p_deadline THEN 'degraded'
      ELSE 'down' END;
  END IF;

  IF NOT have_prev THEN
    why := 'first_evaluation';
  ELSIF new_state = 'unknown' THEN
    why := 'session_drained';
  ELSIF new_state = 'up' THEN
    why := 'success_observed';
  ELSE
    why := 'elapsed_time';
  END IF;

  IF NOT have_prev OR new_state IS DISTINCT FROM cur_state THEN
    INSERT INTO feed_health_events (venue_id, session_id, from_state, to_state, occurred_at, reason, policy_ref)
    VALUES (p_venue, sess_id, cur_state, new_state, p_at, why, p_policy_ref)
    RETURNING id INTO event_id;
    since_at := p_at;
  ELSIF prev.policy_ref IS DISTINCT FROM p_policy_ref
        AND NOT (bound_changed AND prev.state <> 'unknown') THEN
    -- §4.7: a policy change without a state change is still recorded, same-state.
    INSERT INTO feed_health_events (venue_id, session_id, from_state, to_state, occurred_at, reason, policy_ref)
    VALUES (p_venue, sess_id, new_state, new_state, p_at, 'policy_change', p_policy_ref)
    RETURNING id INTO event_id;
  END IF;

  -- §4.6 attempt counts over the window, on the attempt's request time.
  IF sess_id IS NOT NULL THEN
    SELECT
      count(*) FILTER (WHERE r.attempt_id IS NOT NULL
                          OR (NOT live) OR a.requested_at < p_at - make_interval(secs => p_deadline)),
      count(*) FILTER (WHERE (r.attempt_id IS NOT NULL AND r.outcome <> 'ok')
                          OR (r.attempt_id IS NULL
                              AND ((NOT live) OR a.requested_at < p_at - make_interval(secs => p_deadline))))
      INTO att, fail
      FROM poll_attempts a
      LEFT JOIN poll_attempt_results r ON r.attempt_id = a.id AND r.completed_at <= p_at
     WHERE a.venue_id = p_venue AND a.session_id = sess_id
       AND a.requested_at > window_start AND a.requested_at <= p_at;

    -- §4.6a: market-level rejection, on the raw response's received_at, never processed_at.
    WITH w AS (
      SELECT md.status
        FROM market_derivations md
        JOIN poll_responses  pr ON pr.id = md.poll_response_id
        JOIN session_derivations sd ON sd.id = md.derivation_id
       WHERE md.venue_id = p_venue
         AND sd.session_id = sess_id
         AND pr.received_at >  window_start
         AND pr.received_at <= p_at
    )
    SELECT count(*), count(*) FILTER (WHERE status = 'excluded') INTO parsed, rejected FROM w;
  END IF;
  rate := CASE WHEN parsed = 0 THEN NULL ELSE round(rejected::numeric / parsed, 5) END;

  INSERT INTO feed_health_state AS s (
    venue_id, session_id, state, since, evaluated_at, last_success_at, policy_ref,
    attempts_in_window, failures_in_window, markets_parsed_in_window, markets_rejected_in_window,
    rejection_window_seconds, rejection_rate, last_event_id)
  VALUES (
    p_venue, sess_id, new_state, since_at, p_at, CASE WHEN sess_id IS NULL THEN NULL ELSE last_ok END,
    p_policy_ref, att, fail, parsed, rejected, p_window, rate, event_id)
  ON CONFLICT (venue_id) DO UPDATE SET
    session_id = EXCLUDED.session_id, state = EXCLUDED.state, since = EXCLUDED.since,
    evaluated_at = greatest(EXCLUDED.evaluated_at, EXCLUDED.since),
    last_success_at = EXCLUDED.last_success_at, policy_ref = EXCLUDED.policy_ref,
    attempts_in_window = EXCLUDED.attempts_in_window,
    failures_in_window = EXCLUDED.failures_in_window,
    markets_parsed_in_window = EXCLUDED.markets_parsed_in_window,
    markets_rejected_in_window = EXCLUDED.markets_rejected_in_window,
    rejection_window_seconds = EXCLUDED.rejection_window_seconds,
    rejection_rate = EXCLUDED.rejection_rate, last_event_id = EXCLUDED.last_event_id;
  RETURN new_state;
END $fn$
""".replace("__LOCK_BASE__", str(HEALTH_LOCK_BASE))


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
        -- Division-safe: with nothing parsed the rate is governed by the unavailability rule
        -- above, so a non-null rate there is refused by THAT constraint, not a division error.
        CONSTRAINT fhs_rate_matches_counts
          CHECK (rejection_rate IS NULL
                 OR CASE WHEN markets_parsed_in_window = 0 THEN true
                         ELSE rejection_rate = round(markets_rejected_in_window::numeric
                                                     / markets_parsed_in_window, 5) END),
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
    op.execute(EVALUATOR)
    for table in ("feed_health_events", "feed_health_state"):
        op.execute(f"REVOKE ALL ON {table} FROM edgewise_app")
        op.execute(f"GRANT SELECT ON {table} TO edgewise_app")
    op.execute("REVOKE ALL ON SEQUENCE feed_health_events_id_seq FROM edgewise_app")
    op.execute("GRANT SELECT ON SEQUENCE feed_health_events_id_seq TO edgewise_app")
    op.execute(
        "REVOKE ALL ON FUNCTION evaluate_feed_health(bigint,timestamptz,int,int,int,text) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION evaluate_feed_health(bigint,timestamptz,int,int,int,text) "
        "TO edgewise_app"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION evaluate_feed_health(bigint,timestamptz,int,int,int,text)")
    op.execute("DROP TABLE feed_health_state")
    op.execute("DROP TRIGGER feed_health_events_append_only ON feed_health_events")
    op.execute("DROP FUNCTION forbid_health_event_mutation()")
    op.execute("DROP TABLE feed_health_events")
