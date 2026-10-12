"""integrity guards: locks, append-only triggers, the session transition matrix.

Revision ID: 0004_integrity_guards
Revises: 0003_raw_capture

Mechanisms (Build Plan section 11), applied to raw capture:

  trigger-acquired lock   assert_session_active(), assert_session_not_sealed(). The TRIGGER
                          takes FOR SHARE on the session row, so an ordinary INSERT carries the
                          guarantee and a writer that forgot to cooperate cannot bypass it.
  append-only             no UPDATE or DELETE on poll_attempts, poll_attempt_results or
                          poll_responses, ever. Also freezes payload_ref and body_sha256.
  insert + transition     enforce_session_insert(): a session is created planned.
                          enforce_session_transition(): legal origins, write-once timestamps,
                          sealed and failed immutable, and the sealing precondition.
  entry precondition      a session cannot seal while an ok result lacks its response.

Two lock helpers, because one predicate cannot express both rules: new attempts need an
ACTIVE session, but a result or response is finishing accepted work and must be admitted
through closing and draining (Record 3.3).

The sealing race. The insert triggers take FOR SHARE; the sealing UPDATE takes an exclusive
row lock as a matter of course, which conflicts with it. Sealing therefore waits for
in-flight inserts to commit, and a later insert blocks, re-reads 'sealed' and is refused. No
explicit FOR UPDATE is needed. Exactly two serialisations are admissible.
"""

from alembic import op

revision = "0004_integrity_guards"
down_revision = "0003_raw_capture"
branch_labels = None
depends_on = None

APPEND_ONLY = ("poll_attempts", "poll_attempt_results", "poll_responses")


def upgrade() -> None:
    # --- append-only (paths 11, 12, 14, 15c, 20) ---------------------------------------------
    op.execute(
        """
        CREATE FUNCTION forbid_update_delete() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION '% is append-only: % is not permitted', TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'restrict_violation';
        END $$ LANGUAGE plpgsql
        """
    )
    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_update_delete()"
        )

    # --- the two trigger-acquired locks (paths 13, 15, 15b) ----------------------------------
    op.execute(
        """
        -- attempts: new work, active only
        CREATE FUNCTION assert_session_active() RETURNS trigger AS $$
        DECLARE s text;
        BEGIN
          SELECT state INTO s FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
          IF s IS NULL THEN
            RAISE EXCEPTION 'session % does not exist', NEW.session_id
              USING ERRCODE = 'object_not_in_prerequisite_state';
          END IF;
          IF s <> 'active' THEN
            RAISE EXCEPTION 'session % is %: new attempts are not accepted', NEW.session_id, s
              USING ERRCODE = 'object_not_in_prerequisite_state';
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        -- results and responses: finishing accepted work, through drain
        CREATE FUNCTION assert_session_not_sealed() RETURNS trigger AS $$
        DECLARE s text;
        BEGIN
          SELECT state INTO s FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
          IF s IS NULL THEN
            RAISE EXCEPTION 'session % does not exist', NEW.session_id
              USING ERRCODE = 'object_not_in_prerequisite_state';
          END IF;
          IF s NOT IN ('active', 'closing', 'draining') THEN
            RAISE EXCEPTION 'session % is %: captures are closed', NEW.session_id, s
              USING ERRCODE = 'object_not_in_prerequisite_state';
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER poll_attempts_session_active BEFORE INSERT ON poll_attempts "
        "FOR EACH ROW EXECUTE FUNCTION assert_session_active()"
    )
    for table in ("poll_attempt_results", "poll_responses"):
        op.execute(
            f"CREATE TRIGGER {table}_session_not_sealed BEFORE INSERT ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION assert_session_not_sealed()"
        )

    # --- the transition matrix (Record 3.4) ---------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION enforce_session_transition() RETURNS trigger AS $$
        DECLARE missing bigint;
        BEGIN
          IF OLD.state IN ('sealed', 'failed') THEN
            RAISE EXCEPTION 'session % is % and terminal: no column may change', OLD.id, OLD.state
              USING ERRCODE = 'restrict_violation';
          END IF;
          IF NEW.id IS DISTINCT FROM OLD.id OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'session % identity columns are immutable', OLD.id
              USING ERRCODE = 'restrict_violation';
          END IF;
          -- Timestamps are write-once: never changed, never nulled.
          IF OLD.opened_at IS NOT NULL AND NEW.opened_at IS DISTINCT FROM OLD.opened_at THEN
            RAISE EXCEPTION 'session % opened_at is write-once', OLD.id USING ERRCODE = 'restrict_violation';
          END IF;
          IF OLD.closed_at IS NOT NULL AND NEW.closed_at IS DISTINCT FROM OLD.closed_at THEN
            RAISE EXCEPTION 'session % closed_at is write-once', OLD.id USING ERRCODE = 'restrict_violation';
          END IF;
          IF OLD.sealed_at IS NOT NULL AND NEW.sealed_at IS DISTINCT FROM OLD.sealed_at THEN
            RAISE EXCEPTION 'session % sealed_at is write-once', OLD.id USING ERRCODE = 'restrict_violation';
          END IF;
          IF OLD.failure_reason IS NOT NULL AND NEW.failure_reason IS DISTINCT FROM OLD.failure_reason THEN
            RAISE EXCEPTION 'session % failure_reason is write-once', OLD.id USING ERRCODE = 'restrict_violation';
          END IF;
          IF OLD.drain_outcome IS NOT NULL AND NEW.drain_outcome IS DISTINCT FROM OLD.drain_outcome THEN
            RAISE EXCEPTION 'session % drain_outcome is write-once', OLD.id USING ERRCODE = 'restrict_violation';
          END IF;

          IF NEW.state = OLD.state THEN
            -- A same-state write is permitted only to reschedule a session that has not started.
            IF OLD.state = 'planned' THEN
              RETURN NEW;
            END IF;
            RAISE EXCEPTION 'session % is %: only a state transition may update it', OLD.id, OLD.state
              USING ERRCODE = 'object_not_in_prerequisite_state';
          END IF;

          IF NEW.planned_start IS DISTINCT FROM OLD.planned_start
             OR NEW.planned_end IS DISTINCT FROM OLD.planned_end THEN
            RAISE EXCEPTION 'session % planned window is fixed once it leaves planned', OLD.id
              USING ERRCODE = 'restrict_violation';
          END IF;

          IF NOT (   (OLD.state = 'planned'  AND NEW.state = 'active')
                  OR (OLD.state = 'active'   AND NEW.state = 'closing')
                  OR (OLD.state = 'closing'  AND NEW.state = 'draining')
                  OR (OLD.state = 'draining' AND NEW.state = 'sealed')
                  OR (OLD.state IN ('active', 'closing', 'draining') AND NEW.state = 'failed')) THEN
            RAISE EXCEPTION 'session % cannot move from % to %', OLD.id, OLD.state, NEW.state
              USING ERRCODE = 'object_not_in_prerequisite_state';
          END IF;

          IF NEW.state = 'sealed' THEN
            -- Entry precondition (path 15f): an attempt that provably succeeded must have bytes
            -- to replay. The UPDATE already holds the row exclusively, so no in-flight insert
            -- can slip a result in between this count and the commit.
            SELECT count(*) INTO missing
              FROM poll_attempt_results r
             WHERE r.session_id = OLD.id
               AND r.is_ok
               AND NOT EXISTS (SELECT 1 FROM poll_responses p WHERE p.attempt_id = r.attempt_id);
            IF missing > 0 THEN
              RAISE EXCEPTION 'session % cannot seal: % ok result(s) have no response', OLD.id, missing
                USING ERRCODE = 'object_not_in_prerequisite_state';
            END IF;
          END IF;

          RETURN NEW;
        END $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER collection_sessions_transition BEFORE UPDATE ON collection_sessions "
        "FOR EACH ROW EXECUTE FUNCTION enforce_session_transition()"
    )
    op.execute(
        """
        CREATE FUNCTION enforce_session_insert() RETURNS trigger AS $$
        BEGIN
          -- planned is the only state with no legal origin: it is reached by INSERT alone, and
          -- every other state only through enforce_session_transition().
          IF NEW.state <> 'planned' THEN
            RAISE EXCEPTION 'a session is created planned, not %', NEW.state
              USING ERRCODE = 'object_not_in_prerequisite_state';
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER collection_sessions_insert_planned BEFORE INSERT ON collection_sessions "
        "FOR EACH ROW EXECUTE FUNCTION enforce_session_insert()"
    )
    op.execute(
        """
        CREATE FUNCTION forbid_session_delete() RETURNS trigger AS $$
        BEGIN
          -- Only a session that never started may be removed; history is never deleted.
          IF OLD.state <> 'planned' THEN
            RAISE EXCEPTION 'session % is %: sessions are not deleted', OLD.id, OLD.state
              USING ERRCODE = 'restrict_violation';
          END IF;
          RETURN OLD;
        END $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER collection_sessions_no_delete BEFORE DELETE ON collection_sessions "
        "FOR EACH ROW EXECUTE FUNCTION forbid_session_delete()"
    )

    # --- providers (path 22b) -----------------------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION providers_slug_immutable() RETURNS trigger AS $$
        BEGIN
          IF NEW.slug IS DISTINCT FROM OLD.slug THEN
            RAISE EXCEPTION 'provider slug is immutable: configuration and fixtures reference it'
              USING ERRCODE = 'restrict_violation';
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER providers_slug_immutable BEFORE UPDATE ON providers "
        "FOR EACH ROW EXECUTE FUNCTION providers_slug_immutable()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER providers_slug_immutable ON providers")
    op.execute("DROP FUNCTION providers_slug_immutable()")
    op.execute("DROP TRIGGER collection_sessions_no_delete ON collection_sessions")
    op.execute("DROP FUNCTION forbid_session_delete()")
    op.execute("DROP TRIGGER collection_sessions_insert_planned ON collection_sessions")
    op.execute("DROP FUNCTION enforce_session_insert()")
    op.execute("DROP TRIGGER collection_sessions_transition ON collection_sessions")
    op.execute("DROP FUNCTION enforce_session_transition()")
    for table in ("poll_attempt_results", "poll_responses"):
        op.execute(f"DROP TRIGGER {table}_session_not_sealed ON {table}")
    op.execute("DROP TRIGGER poll_attempts_session_active ON poll_attempts")
    op.execute("DROP FUNCTION assert_session_not_sealed()")
    op.execute("DROP FUNCTION assert_session_active()")
    for table in APPEND_ONLY:
        op.execute(f"DROP TRIGGER {table}_append_only ON {table}")
    op.execute("DROP FUNCTION forbid_update_delete()")
