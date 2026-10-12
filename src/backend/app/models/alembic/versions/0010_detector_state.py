"""Durable, replay-separated detector scopes and input claims.

Revision ID: 0010_detector_state
Revises: 0009_derivation_guards
"""

from alembic import op

revision = "0010_detector_state"
down_revision = "0009_derivation_guards"
branch_labels = None
depends_on = None

TABLES = (
    "discrepancy_quotes",
    "discrepancies",
    "detector_checkpoints",
    "detector_inputs",
    "detector_scopes",
)


def upgrade() -> None:
    op.execute("""
      CREATE TABLE detector_scopes (
        id bigserial PRIMARY KEY,
        scope_key text NOT NULL,
        derivation_id bigint NOT NULL REFERENCES session_derivations(id) ON DELETE RESTRICT,
        run_id bigint,
        is_live boolean GENERATED ALWAYS AS (run_id IS NULL) STORED,
        created_at timestamptz NOT NULL,
        UNIQUE (id, derivation_id), UNIQUE (id, is_live)
      )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_live_detector_scope ON detector_scopes(scope_key, derivation_id) WHERE run_id IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_replay_detector_scope ON detector_scopes(scope_key, derivation_id, run_id) WHERE run_id IS NOT NULL"
    )
    op.execute("""
      CREATE TABLE detector_inputs (
        scope_id bigint NOT NULL,
        seq bigint NOT NULL CHECK (seq > 0),
        market_snapshot_id bigint NOT NULL,
        derivation_id bigint NOT NULL,
        decision text NOT NULL CHECK (decision IN ('qualifying','no_discrepancy','insufficient_coverage','detection_error')),
        decision_reason text,
        claimed_at timestamptz NOT NULL,
        PRIMARY KEY(scope_id, seq), UNIQUE(scope_id, market_snapshot_id),
        FOREIGN KEY(scope_id, derivation_id) REFERENCES detector_scopes(id, derivation_id) ON DELETE RESTRICT,
        FOREIGN KEY(market_snapshot_id, derivation_id) REFERENCES market_snapshots(id, derivation_id) ON DELETE RESTRICT,
        CHECK ((decision IN ('insufficient_coverage','detection_error')) = (decision_reason IS NOT NULL))
      )
    """)
    op.execute("""
      CREATE TABLE detector_checkpoints (
        scope_id bigint PRIMARY KEY REFERENCES detector_scopes(id) ON DELETE RESTRICT,
        last_seq bigint NOT NULL CHECK(last_seq >= 0), epoch bigint NOT NULL CHECK(epoch >= 0),
        updated_at timestamptz NOT NULL
      )
    """)
    op.execute("""
      CREATE TABLE discrepancies (
        id bigserial PRIMARY KEY, scope_id bigint NOT NULL, seq bigint NOT NULL,
        event_id bigint NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
        canonical_outcome_id bigint NOT NULL REFERENCES canonical_outcomes(id) ON DELETE RESTRICT,
        statistic numeric(18,12) NOT NULL, detector_method text NOT NULL, threshold_ref text NOT NULL,
        screening_label text NOT NULL CHECK(screening_label = 'experimental'), detected_at timestamptz NOT NULL,
        is_live boolean NOT NULL, UNIQUE(scope_id, seq),
        FOREIGN KEY(scope_id, seq) REFERENCES detector_inputs(scope_id, seq) ON DELETE RESTRICT,
        FOREIGN KEY(scope_id, is_live) REFERENCES detector_scopes(id, is_live) ON DELETE RESTRICT
      )
    """)
    op.execute("""
      CREATE TABLE discrepancy_quotes (
        discrepancy_id bigint NOT NULL REFERENCES discrepancies(id) ON DELETE RESTRICT,
        venue_id bigint NOT NULL, market_snapshot_id bigint NOT NULL, canonical_outcome_id bigint NOT NULL,
        implied_probability numeric(18,12) NOT NULL CHECK(implied_probability > 0 AND implied_probability < 1),
        provider_ts timestamptz, received_ts timestamptz NOT NULL, PRIMARY KEY(discrepancy_id, venue_id),
        FOREIGN KEY(market_snapshot_id, canonical_outcome_id) REFERENCES derived_quotes(market_snapshot_id, canonical_outcome_id) ON DELETE RESTRICT,
        FOREIGN KEY(market_snapshot_id, venue_id) REFERENCES market_snapshots(id, venue_id) ON DELETE RESTRICT
      )
    """)
    op.execute("""
      CREATE FUNCTION freeze_detector_scope() RETURNS trigger AS $$
      BEGIN RAISE EXCEPTION 'detector scopes are immutable' USING ERRCODE='restrict_violation'; END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER detector_scopes_immutable BEFORE UPDATE OR DELETE ON detector_scopes FOR EACH ROW EXECUTE FUNCTION freeze_detector_scope()"
    )
    op.execute("""
      CREATE FUNCTION advance_detector_checkpoint() RETURNS trigger AS $$
      BEGIN
        IF NEW.scope_id <> OLD.scope_id OR NEW.last_seq <> OLD.last_seq + 1 OR NEW.epoch <> OLD.epoch + 1 OR
           NOT EXISTS (SELECT 1 FROM detector_inputs WHERE scope_id=OLD.scope_id AND seq=NEW.last_seq) THEN
          RAISE EXCEPTION 'checkpoint must advance densely for a recorded input' USING ERRCODE='check_violation';
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER detector_checkpoints_advance BEFORE UPDATE ON detector_checkpoints FOR EACH ROW EXECUTE FUNCTION advance_detector_checkpoint()"
    )
    op.execute("""
      CREATE FUNCTION assert_dense_detector_input() RETURNS trigger AS $$
      DECLARE current_seq bigint;
      BEGIN
        SELECT last_seq INTO current_seq FROM detector_checkpoints
          WHERE scope_id=NEW.scope_id FOR UPDATE;
        IF current_seq IS NULL OR NEW.seq <> current_seq + 1 THEN
          RAISE EXCEPTION 'detector input sequence must be the next dense checkpoint value'
            USING ERRCODE='check_violation';
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER detector_inputs_dense BEFORE INSERT ON detector_inputs FOR EACH ROW EXECUTE FUNCTION assert_dense_detector_input()"
    )
    op.execute("""
      CREATE FUNCTION forbid_detector_mutation() RETURNS trigger AS $$
      BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE='restrict_violation'; END $$ LANGUAGE plpgsql
    """)
    for table in ("detector_inputs", "discrepancies", "discrepancy_quotes"):
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION forbid_detector_mutation()"
        )
    op.execute(
        "CREATE TRIGGER detector_checkpoints_no_delete BEFORE DELETE ON detector_checkpoints FOR EACH ROW EXECUTE FUNCTION forbid_detector_mutation()"
    )
    for table in TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM edgewise_app")
        op.execute(f"GRANT SELECT ON {table} TO edgewise_app")
    for table in ("detector_scopes_id_seq", "discrepancies_id_seq"):
        op.execute(f"REVOKE ALL ON SEQUENCE {table} FROM edgewise_app")
        op.execute(f"GRANT SELECT ON SEQUENCE {table} TO edgewise_app")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS detector_checkpoints_no_delete ON detector_checkpoints")
    op.execute("DROP TRIGGER IF EXISTS discrepancies_immutable ON discrepancies")
    op.execute("DROP TRIGGER IF EXISTS discrepancy_quotes_immutable ON discrepancy_quotes")
    op.execute("DROP TRIGGER IF EXISTS detector_inputs_immutable ON detector_inputs")
    op.execute("DROP TRIGGER IF EXISTS detector_inputs_dense ON detector_inputs")
    op.execute("DROP FUNCTION IF EXISTS forbid_detector_mutation()")
    op.execute("DROP FUNCTION IF EXISTS assert_dense_detector_input()")
    op.execute("DROP TRIGGER IF EXISTS detector_checkpoints_advance ON detector_checkpoints")
    op.execute("DROP FUNCTION IF EXISTS advance_detector_checkpoint()")
    op.execute("DROP TRIGGER IF EXISTS detector_scopes_immutable ON detector_scopes")
    op.execute("DROP FUNCTION IF EXISTS freeze_detector_scope()")
    for table in TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM edgewise_app")
        op.execute(f"DROP TABLE {table}")
