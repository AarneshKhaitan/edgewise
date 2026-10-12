"""Close parent-version and detector-evidence provenance gaps.

Revision ID: 0011_wave2_integrity_followups
Revises: 0010_detector_state
"""

from alembic import op

revision = "0011_wave2_integrity_followups"
down_revision = "0010_detector_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keep every versioned derived row structurally bound to its derivation.
    op.execute("ALTER TABLE session_derivations ADD UNIQUE (id, transform_version)")
    op.execute(
        "ALTER TABLE market_snapshots ADD CONSTRAINT uq_snapshot_derivation_transform "
        "UNIQUE (id, derivation_id, transform_version)"
    )
    op.execute(
        "ALTER TABLE market_snapshots ADD CONSTRAINT fk_snapshot_derivation_transform "
        "FOREIGN KEY (derivation_id, transform_version) "
        "REFERENCES session_derivations(id, transform_version) ON DELETE RESTRICT"
    )
    op.execute("ALTER TABLE derived_quotes ADD COLUMN derivation_id bigint")
    op.execute(
        "UPDATE derived_quotes q SET derivation_id=s.derivation_id "
        "FROM market_snapshots s WHERE s.id=q.market_snapshot_id"
    )
    op.execute("""
      CREATE FUNCTION bind_quote_derivation() RETURNS trigger AS $$
      BEGIN
        IF NEW.derivation_id IS NULL THEN
          SELECT derivation_id INTO NEW.derivation_id FROM market_snapshots WHERE id=NEW.market_snapshot_id;
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute("""
      CREATE TRIGGER derived_quotes_bind_derivation BEFORE INSERT ON derived_quotes
      FOR EACH ROW EXECUTE FUNCTION bind_quote_derivation()
    """)
    op.execute("ALTER TABLE derived_quotes ALTER COLUMN derivation_id SET NOT NULL")
    op.execute(
        "ALTER TABLE derived_quotes ADD CONSTRAINT fk_quote_snapshot_transform "
        "FOREIGN KEY (market_snapshot_id, derivation_id, transform_version) "
        "REFERENCES market_snapshots(id, derivation_id, transform_version) ON DELETE RESTRICT"
    )

    # Capture the response's venue identity once, then bind first-seen provenance to both venue
    # and session. The attempt composite FK prevents a response from claiming another venue.
    op.execute(
        "ALTER TABLE poll_attempts ADD CONSTRAINT uq_attempt_id_session_venue "
        "UNIQUE (id, session_id, venue_id)"
    )
    op.execute("ALTER TABLE poll_responses ADD UNIQUE (id, session_id, venue_id)")
    op.execute(
        "ALTER TABLE poll_responses ADD CONSTRAINT fk_response_attempt_session_venue "
        "FOREIGN KEY (attempt_id, session_id, venue_id) "
        "REFERENCES poll_attempts(id, session_id, venue_id) ON DELETE RESTRICT"
    )
    op.execute("ALTER TABLE venue_observations ADD COLUMN first_seen_session_id bigint")
    op.execute(
        "UPDATE venue_observations o SET first_seen_session_id=r.session_id "
        "FROM poll_responses r WHERE r.id=o.first_seen_response_id"
    )
    op.execute("""
      CREATE FUNCTION bind_observation_first_seen() RETURNS trigger AS $$
      BEGIN
        IF NEW.first_seen_session_id IS NULL THEN
          SELECT session_id INTO NEW.first_seen_session_id FROM poll_responses
          WHERE id=NEW.first_seen_response_id;
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute("""
      CREATE TRIGGER venue_observations_bind_first_seen BEFORE INSERT ON venue_observations
      FOR EACH ROW EXECUTE FUNCTION bind_observation_first_seen()
    """)
    op.execute("ALTER TABLE venue_observations ALTER COLUMN first_seen_session_id SET NOT NULL")
    op.execute(
        "ALTER TABLE venue_observations DROP CONSTRAINT venue_observations_first_seen_response_id_fkey"
    )
    op.execute(
        "ALTER TABLE venue_observations ADD CONSTRAINT fk_observation_first_seen_provenance "
        "FOREIGN KEY (first_seen_response_id, first_seen_session_id, venue_id) "
        "REFERENCES poll_responses(id, session_id, venue_id) ON DELETE RESTRICT"
    )

    op.execute(
        "ALTER TABLE discrepancies ADD CONSTRAINT discrepancies_threshold_ref_nonblank "
        "CHECK (length(btrim(threshold_ref)) > 0)"
    )
    op.execute("""
      CREATE TABLE detector_input_quotes (
        scope_id bigint NOT NULL,
        seq bigint NOT NULL,
        venue_id bigint NOT NULL,
        market_snapshot_id bigint NOT NULL,
        canonical_outcome_id bigint NOT NULL,
        implied_probability numeric(18,12) NOT NULL CHECK(implied_probability > 0 AND implied_probability < 1),
        provider_ts timestamptz,
        received_ts timestamptz NOT NULL,
        PRIMARY KEY(scope_id, seq, venue_id, canonical_outcome_id),
        FOREIGN KEY(scope_id, seq) REFERENCES detector_inputs(scope_id, seq) ON DELETE RESTRICT,
        FOREIGN KEY(market_snapshot_id, venue_id) REFERENCES market_snapshots(id, venue_id) ON DELETE RESTRICT,
        FOREIGN KEY(market_snapshot_id, canonical_outcome_id)
          REFERENCES derived_quotes(market_snapshot_id, canonical_outcome_id) ON DELETE RESTRICT
      )
    """)
    op.execute("""
      CREATE FUNCTION forbid_detector_input_quote_mutation() RETURNS trigger AS $$
      BEGIN RAISE EXCEPTION 'detector_input_quotes is append-only' USING ERRCODE='restrict_violation'; END $$ LANGUAGE plpgsql
    """)
    op.execute("""
      CREATE TRIGGER detector_input_quotes_immutable BEFORE UPDATE OR DELETE ON detector_input_quotes
      FOR EACH ROW EXECUTE FUNCTION forbid_detector_input_quote_mutation()
    """)
    op.execute("REVOKE ALL ON detector_input_quotes FROM edgewise_app")
    op.execute("GRANT SELECT ON detector_input_quotes TO edgewise_app")


def downgrade() -> None:
    op.execute("DROP TABLE detector_input_quotes")
    op.execute("DROP FUNCTION forbid_detector_input_quote_mutation()")
    op.execute("ALTER TABLE discrepancies DROP CONSTRAINT discrepancies_threshold_ref_nonblank")
    op.execute(
        "ALTER TABLE venue_observations DROP CONSTRAINT fk_observation_first_seen_provenance"
    )
    op.execute(
        "ALTER TABLE venue_observations ADD CONSTRAINT venue_observations_first_seen_response_id_fkey "
        "FOREIGN KEY (first_seen_response_id) REFERENCES poll_responses(id) ON DELETE RESTRICT"
    )
    op.execute("ALTER TABLE venue_observations DROP COLUMN first_seen_session_id")
    op.execute("ALTER TABLE poll_responses DROP CONSTRAINT fk_response_attempt_session_venue")
    op.execute(
        "ALTER TABLE poll_responses DROP CONSTRAINT poll_responses_id_session_id_venue_id_key"
    )
    op.execute("ALTER TABLE poll_attempts DROP CONSTRAINT uq_attempt_id_session_venue")
    op.execute("ALTER TABLE derived_quotes DROP CONSTRAINT fk_quote_snapshot_transform")
    op.execute("ALTER TABLE derived_quotes DROP COLUMN derivation_id")
    op.execute("DROP TRIGGER derived_quotes_bind_derivation ON derived_quotes")
    op.execute("DROP FUNCTION bind_quote_derivation()")
    op.execute("DROP TRIGGER venue_observations_bind_first_seen ON venue_observations")
    op.execute("DROP FUNCTION bind_observation_first_seen()")
    op.execute("ALTER TABLE market_snapshots DROP CONSTRAINT fk_snapshot_derivation_transform")
    op.execute("ALTER TABLE market_snapshots DROP CONSTRAINT uq_snapshot_derivation_transform")
    op.execute(
        "ALTER TABLE session_derivations DROP CONSTRAINT session_derivations_id_transform_version_key"
    )
