"""Lock derivation writes, enforce completion, and freeze derived provenance.

Revision ID: 0009_derivation_guards
Revises: 0008_derivation_layer
"""

from alembic import op

revision = "0009_derivation_guards"
down_revision = "0008_derivation_layer"
branch_labels = None
depends_on = None

ROLE = "edgewise_app"
DERIVED = (
    "response_derivations",
    "response_markets",
    "market_derivations",
    "market_snapshots",
    "venue_observations",
    "outcome_quotes",
    "derived_quotes",
    "quote_confirmations",
)


def upgrade() -> None:
    op.execute("""
      CREATE FUNCTION forbid_derived_mutation() RETURNS trigger AS $$
      BEGIN
        RAISE EXCEPTION '% is immutable: % is not permitted', TG_TABLE_NAME, TG_OP
          USING ERRCODE = 'restrict_violation';
      END $$ LANGUAGE plpgsql
    """)
    for table in DERIVED:
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_derived_mutation()"
        )

    op.execute("""
      CREATE FUNCTION enforce_market_enumeration_order() RETURNS trigger AS $$
      DECLARE accounted_market bigint;
      BEGIN
        -- Both sides lock the response accounting row. Enumeration commits before market
        -- accounting; after the first market row exists, the source set is closed.
        PERFORM 1 FROM response_derivations
          WHERE derivation_id = NEW.derivation_id
            AND poll_response_id = NEW.poll_response_id
          FOR UPDATE;
        IF NOT FOUND THEN
          RAISE EXCEPTION 'response must be accounted before market enumeration'
            USING ERRCODE = 'check_violation';
        END IF;
        IF TG_TABLE_NAME = 'response_markets' THEN
          SELECT provider_market_id INTO accounted_market FROM market_derivations
            WHERE derivation_id = NEW.derivation_id
              AND poll_response_id = NEW.poll_response_id
            LIMIT 1;
          IF accounted_market IS NOT NULL THEN
            RAISE EXCEPTION 'market enumeration cannot be extended after market accounting begins'
              USING ERRCODE = 'check_violation';
          END IF;
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER response_markets_enumeration_order BEFORE INSERT ON response_markets "
        "FOR EACH ROW EXECUTE FUNCTION enforce_market_enumeration_order()"
    )
    op.execute(
        "CREATE TRIGGER market_derivations_enumeration_order BEFORE INSERT ON market_derivations "
        "FOR EACH ROW EXECUTE FUNCTION enforce_market_enumeration_order()"
    )
    op.execute(
        "CREATE TRIGGER session_derivations_delete BEFORE DELETE ON session_derivations "
        "FOR EACH ROW EXECUTE FUNCTION forbid_derived_mutation()"
    )

    op.execute("""
      CREATE FUNCTION assert_derivation_building() RETURNS trigger AS $$
      DECLARE d bigint; state_now text; mapping_ver int; expected_version int;
      BEGIN
        IF TG_TABLE_NAME = 'response_markets' THEN
          d := NEW.derivation_id;
        ELSIF TG_TABLE_NAME = 'market_snapshots' THEN
          d := NEW.derivation_id;
        ELSIF TG_TABLE_NAME IN ('outcome_quotes','derived_quotes') THEN
          SELECT derivation_id INTO d FROM market_snapshots WHERE id = NEW.market_snapshot_id;
        ELSE
          d := NEW.derivation_id;
        END IF;
        SELECT state, mapping_version INTO state_now, mapping_ver
          FROM session_derivations WHERE id = d FOR SHARE;
        IF state_now IS DISTINCT FROM 'building' THEN
          RAISE EXCEPTION 'derivation % is not building', d
            USING ERRCODE = 'object_not_in_prerequisite_state';
        END IF;
        IF TG_TABLE_NAME = 'market_derivations' THEN
          SELECT mapping_version INTO expected_version FROM provider_markets WHERE id = NEW.provider_market_id;
          IF expected_version IS DISTINCT FROM mapping_ver THEN
            RAISE EXCEPTION 'provider market mapping version does not match derivation %', d
              USING ERRCODE = 'check_violation';
          END IF;
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    for table in DERIVED:
        if table == "venue_observations":
            continue
        op.execute(
            f"CREATE TRIGGER {table}_building BEFORE INSERT ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION assert_derivation_building()"
        )

    op.execute("""
      CREATE FUNCTION enforce_derivation_insert() RETURNS trigger AS $$
      DECLARE session_state text;
      BEGIN
        IF NEW.state <> 'building' THEN
          RAISE EXCEPTION 'derivations must be created building'
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT state INTO session_state FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
        IF (NEW.mode = 'batch' AND session_state <> 'sealed') OR
           (NEW.mode = 'live' AND session_state NOT IN ('active','closing','draining')) THEN
          RAISE EXCEPTION 'session state % is incompatible with % derivation', session_state, NEW.mode
            USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute("""
      CREATE FUNCTION enforce_derivation_transition() RETURNS trigger AS $$
      DECLARE missing_response bigint; missing_enum bigint; missing_account bigint; missing_snapshot bigint;
        current_session_state text;
      BEGIN
        IF OLD.state <> 'building' OR NEW.state NOT IN ('complete','abandoned') THEN
          RAISE EXCEPTION 'derivation % is terminal and immutable or transition is invalid', OLD.id
            USING ERRCODE = 'object_not_in_prerequisite_state';
        END IF;
        IF (to_jsonb(NEW) - ARRAY['state','settled_at','abandon_reason']) IS DISTINCT FROM
           (to_jsonb(OLD) - ARRAY['state','settled_at','abandon_reason']) THEN
          RAISE EXCEPTION 'derivation identity and versions are immutable'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.state = 'abandoned' THEN
          IF NEW.abandon_reason IS NULL OR btrim(NEW.abandon_reason) = '' OR NEW.settled_at IS NULL THEN
            RAISE EXCEPTION 'abandonment requires a reason and settled_at'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END IF;
        SELECT state INTO current_session_state FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
        IF current_session_state <> 'sealed' THEN
          RAISE EXCEPTION 'completion requires sealed session (currently %)', current_session_state
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT p.id INTO missing_response FROM poll_responses p
          WHERE p.session_id = NEW.session_id
            AND NOT EXISTS (SELECT 1 FROM response_derivations r
              WHERE r.derivation_id = NEW.id AND r.poll_response_id = p.id)
          LIMIT 1;
        IF missing_response IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 2: response % is unaccounted', missing_response
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT r.poll_response_id INTO missing_enum FROM response_derivations r
          WHERE r.derivation_id = NEW.id AND r.status = 'derived'
            AND NOT EXISTS (SELECT 1 FROM response_markets m
              WHERE m.derivation_id = r.derivation_id AND m.poll_response_id = r.poll_response_id)
          LIMIT 1;
        IF missing_enum IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 3: derived response % has no enumeration', missing_enum
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT m.poll_response_id INTO missing_account FROM response_markets m
          WHERE m.derivation_id = NEW.id AND NOT EXISTS (
            SELECT 1 FROM market_derivations md JOIN provider_markets pm
              ON pm.id = md.provider_market_id AND pm.mapping_version = NEW.mapping_version
             WHERE md.derivation_id = m.derivation_id AND md.poll_response_id = m.poll_response_id
               AND md.provider_market_key = m.provider_market_key)
          LIMIT 1;
        IF missing_account IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 4: enumerated market in response % lacks accounting', missing_account
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT md.poll_response_id INTO missing_snapshot FROM market_derivations md
          WHERE md.derivation_id = NEW.id AND md.status = 'derived'
            AND NOT EXISTS (SELECT 1 FROM market_snapshots s
              WHERE s.derivation_id = md.derivation_id AND s.poll_response_id = md.poll_response_id
                AND s.provider_market_id = md.provider_market_id)
          LIMIT 1;
        IF missing_snapshot IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 5: derived market in response % has no snapshot', missing_snapshot
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.settled_at IS NULL OR NEW.settled_at < NEW.started_at THEN
          RAISE EXCEPTION 'completion requires valid settled_at' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER session_derivations_insert BEFORE INSERT ON session_derivations "
        "FOR EACH ROW EXECUTE FUNCTION enforce_derivation_insert()"
    )
    op.execute(
        "CREATE TRIGGER session_derivations_transition BEFORE UPDATE ON session_derivations "
        "FOR EACH ROW EXECUTE FUNCTION enforce_derivation_transition()"
    )

    op.execute("""
      CREATE FUNCTION assert_complete_outcome_set() RETURNS trigger AS $$
      DECLARE snapshot_event bigint; state_now text; total_outcomes bigint; total_quotes bigint;
      BEGIN
        SELECT s.event_id, s.outcome_set_state INTO snapshot_event, state_now
          FROM market_snapshots s WHERE s.id = NEW.market_snapshot_id FOR UPDATE;
        IF state_now <> 'complete' THEN
          RAISE EXCEPTION 'snapshot % is incomplete; cannot derive quotes', NEW.market_snapshot_id
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT count(*) INTO total_outcomes FROM canonical_outcomes
          WHERE event_id = snapshot_event AND retired_at IS NULL;
        SELECT count(*) INTO total_quotes FROM outcome_quotes WHERE market_snapshot_id = NEW.market_snapshot_id;
        IF total_quotes <> total_outcomes THEN
          RAISE EXCEPTION 'snapshot % covers %/% canonical outcomes: cannot de-vig',
            NEW.market_snapshot_id, total_quotes, total_outcomes USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER derived_quotes_complete BEFORE INSERT ON derived_quotes "
        "FOR EACH ROW EXECUTE FUNCTION assert_complete_outcome_set()"
    )

    # Configuration remains a read-only input. The app cannot forge derivation output or
    # disable its own integrity triggers; all write paths belong to controlled workers.
    for table in (*DERIVED, "session_derivations"):
        op.execute(f"REVOKE ALL ON {table} FROM {ROLE}")
        op.execute(f"GRANT SELECT ON {table} TO {ROLE}")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS response_markets_enumeration_order ON response_markets")
    op.execute("DROP TRIGGER IF EXISTS market_derivations_enumeration_order ON market_derivations")
    op.execute("DROP FUNCTION enforce_market_enumeration_order()")
    for table in (*DERIVED, "session_derivations"):
        for suffix in ("immutable", "building"):
            op.execute(f"DROP TRIGGER IF EXISTS {table}_{suffix} ON {table}")
    op.execute("DROP TRIGGER IF EXISTS session_derivations_transition ON session_derivations")
    op.execute("DROP TRIGGER IF EXISTS session_derivations_insert ON session_derivations")
    op.execute("DROP TRIGGER IF EXISTS session_derivations_delete ON session_derivations")
    op.execute("DROP TRIGGER IF EXISTS derived_quotes_complete ON derived_quotes")
    op.execute("DROP FUNCTION assert_complete_outcome_set()")
    op.execute("DROP FUNCTION enforce_derivation_transition()")
    op.execute("DROP FUNCTION enforce_derivation_insert()")
    op.execute("DROP FUNCTION assert_derivation_building()")
    op.execute("DROP FUNCTION forbid_derived_mutation()")
