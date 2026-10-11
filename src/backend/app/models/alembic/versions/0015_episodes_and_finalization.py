"""Episodes, immutable revisions, scope finalization, and the deterministic backfill (Wave 3 §3).

Revision ID: 0015_episodes_and_finalization
Revises: 0014_b1_venues_fomc_mapping_v1

The backfill does not assume an empty `discrepancies` table. Under an exclusive transaction-
scoped advisory lock (the detector takes the same key shared), it asserts preflight P1-P4,
replays `detector_inputs` in recorded `(scope_id, seq)` order through the §3.3 rules, binds every
existing discrepancy to its episode and revision 1, and finalizes only scopes with nothing left
unprocessed. The replay rules are written out here rather than imported: a migration must not
change behaviour when application code later does. E-11 proves parity with the online path.
"""

from __future__ import annotations

import logging

import sqlalchemy as sa
from alembic import op

revision = "0015_episodes_and_finalization"
down_revision = "0014_b1_venues_fomc_mapping_v1"
branch_labels = None
depends_on = None

# Shared with app/detector/worker.py; a test asserts they agree.
DETECTOR_ADVISORY_KEY = 7265000301
CLOSE_AFTER = 3
REVISION_POLICY_REF = "b17-deferred-single-revision"
NEW_TABLES = ("episodes", "episode_revisions", "detector_scope_finalizations")


class BackfillPreflightError(RuntimeError):
    """A P1-P4 assertion failed; nothing was changed."""


def _ddl() -> None:
    op.execute("""
      CREATE TABLE episodes (
        id                   bigserial PRIMARY KEY,
        scope_id             bigint NOT NULL REFERENCES detector_scopes(id) ON DELETE RESTRICT,
        event_id             bigint NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
        canonical_outcome_id bigint NOT NULL REFERENCES canonical_outcomes(id) ON DELETE RESTRICT,
        is_live              boolean NOT NULL,
        state                text NOT NULL CHECK (state IN ('open','closed')),
        opened_at            timestamptz NOT NULL,
        opened_seq           bigint NOT NULL,
        closed_at            timestamptz,
        closed_seq           bigint,
        close_reason         text,
        consecutive_below    int NOT NULL DEFAULT 0 CHECK (consecutive_below >= 0),
        threshold_ref        text NOT NULL CHECK (btrim(threshold_ref) <> ''),
        screening_label      text NOT NULL CHECK (screening_label = 'experimental'),
        UNIQUE (id, scope_id),
        FOREIGN KEY (scope_id, is_live) REFERENCES detector_scopes (id, is_live) ON DELETE RESTRICT,
        FOREIGN KEY (canonical_outcome_id, event_id)
          REFERENCES canonical_outcomes (id, event_id) ON DELETE RESTRICT,
        CONSTRAINT episodes_closed_at_matches_state CHECK ((state = 'closed') = (closed_at IS NOT NULL)),
        CONSTRAINT episodes_closed_seq_matches_state CHECK ((state = 'closed') = (closed_seq IS NOT NULL)),
        CONSTRAINT episodes_close_reason_matches_state CHECK ((state = 'closed') = (close_reason IS NOT NULL)),
        CHECK (closed_at  IS NULL OR closed_at  >= opened_at),
        CHECK (closed_seq IS NULL OR closed_seq >= opened_seq),
        CONSTRAINT episodes_close_reason_listed CHECK (close_reason IS NULL
               OR close_reason IN ('below_threshold_three_cycles','scope_finalized'))
      )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_open_episode "
        "ON episodes (scope_id, event_id, canonical_outcome_id) WHERE state = 'open'"
    )
    op.execute("""
      CREATE TABLE episode_revisions (
        episode_id  bigint NOT NULL REFERENCES episodes(id) ON DELETE RESTRICT,
        revision    int    NOT NULL CHECK (revision >= 1),
        created_at  timestamptz NOT NULL,
        created_seq bigint NOT NULL,
        reason      text   NOT NULL CHECK (reason IN ('episode_opened','material_change')),
        policy_ref  text   NOT NULL CHECK (btrim(policy_ref) <> ''),
        statistic   numeric(18,12) NOT NULL,
        PRIMARY KEY (episode_id, revision),
        CONSTRAINT episode_revisions_first_is_opening CHECK ((revision = 1) = (reason = 'episode_opened'))
      )
    """)
    op.execute("""
      CREATE TABLE detector_scope_finalizations (
        scope_id             bigint PRIMARY KEY REFERENCES detector_scopes(id) ON DELETE RESTRICT,
        finalized_at         timestamptz NOT NULL,
        last_seq_at_finalize bigint NOT NULL CHECK (last_seq_at_finalize >= 0),
        episodes_closed      int NOT NULL CHECK (episodes_closed >= 0)
      )
    """)
    # Mutable while open, frozen once closed (§3.7): the third mechanism class.
    op.execute("""
      CREATE FUNCTION guard_episode_update() RETURNS trigger AS $$
      BEGIN
        IF TG_OP = 'DELETE' THEN
          RAISE EXCEPTION 'episodes cannot be deleted' USING ERRCODE = 'restrict_violation';
        END IF;
        IF OLD.state = 'closed' THEN
          RAISE EXCEPTION 'episode % is closed and immutable', OLD.id
            USING ERRCODE = 'object_not_in_prerequisite_state';
        END IF;
        IF (NEW.id, NEW.scope_id, NEW.event_id, NEW.canonical_outcome_id, NEW.opened_at,
            NEW.opened_seq, NEW.is_live)
           IS DISTINCT FROM
           (OLD.id, OLD.scope_id, OLD.event_id, OLD.canonical_outcome_id, OLD.opened_at,
            OLD.opened_seq, OLD.is_live) THEN
          RAISE EXCEPTION 'episode identity columns are immutable' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER episodes_close_gated BEFORE UPDATE OR DELETE ON episodes "
        "FOR EACH ROW EXECUTE FUNCTION guard_episode_update()"
    )
    for table in ("episode_revisions", "detector_scope_finalizations"):
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_detector_mutation()"
        )
    # Path 64. Named to fire after detector_inputs_dense, which already holds the checkpoint lock
    # the finalizer takes, so the finalization row is read after serialising with the finalizer.
    op.execute("""
      CREATE FUNCTION refuse_finalized_scope_input() RETURNS trigger AS $$
      BEGIN
        IF EXISTS (SELECT 1 FROM detector_scope_finalizations WHERE scope_id = NEW.scope_id) THEN
          RAISE EXCEPTION 'detector scope % is finalized', NEW.scope_id
            USING ERRCODE = 'object_not_in_prerequisite_state';
        END IF;
        RETURN NEW;
      END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER detector_inputs_zz_not_finalized BEFORE INSERT ON detector_inputs "
        "FOR EACH ROW EXECUTE FUNCTION refuse_finalized_scope_input()"
    )
    op.execute("ALTER TABLE discrepancies ADD COLUMN episode_id bigint")
    op.execute(
        "ALTER TABLE discrepancies ADD COLUMN episode_revision int CHECK (episode_revision >= 1)"
    )
    for table in NEW_TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM edgewise_app")
        op.execute(f"GRANT SELECT ON {table} TO edgewise_app")
    op.execute("REVOKE ALL ON SEQUENCE episodes_id_seq FROM edgewise_app")
    op.execute("GRANT SELECT ON SEQUENCE episodes_id_seq TO edgewise_app")


def _scalar(conn, sql: str, **params):
    return conn.execute(sa.text(sql), params).scalar()


def _preflight(conn) -> None:
    # P3 first: exclusivity before any enumeration. A worker holding the shared key means a
    # detector is mid-transaction; the migration aborts rather than racing it.
    if not _scalar(conn, "SELECT pg_try_advisory_xact_lock(:k)", k=DETECTOR_ADVISORY_KEY):
        raise BackfillPreflightError("P3: a detector worker holds the detector lock")
    unmapped = _scalar(
        conn,
        "SELECT count(*) FROM discrepancies d LEFT JOIN detector_inputs di "
        "ON di.scope_id = d.scope_id AND di.seq = d.seq AND di.decision = 'qualifying' "
        "WHERE di.seq IS NULL",
    )
    if unmapped:
        raise BackfillPreflightError(
            f"P1: {unmapped} discrepancies lack a qualifying detector input at their (scope, seq)"
        )
    disagreeing = _scalar(
        conn,
        "SELECT count(*) FROM discrepancies d "
        "JOIN detector_inputs di ON di.scope_id = d.scope_id AND di.seq = d.seq "
        "JOIN market_snapshots ms ON ms.id = di.market_snapshot_id "
        "WHERE ms.event_id <> d.event_id "
        "OR EXISTS (SELECT 1 FROM discrepancy_quotes q WHERE q.discrepancy_id = d.id "
        "           AND q.canonical_outcome_id <> d.canonical_outcome_id) "
        "OR NOT EXISTS (SELECT 1 FROM detector_input_quotes iq WHERE iq.scope_id = d.scope_id "
        "               AND iq.seq = d.seq AND iq.canonical_outcome_id = d.canonical_outcome_id)",
    )
    if disagreeing:
        raise BackfillPreflightError(
            f"P2: {disagreeing} discrepancies disagree with their recorded detector evidence"
        )


def _replay(conn) -> list[int]:
    """Replay every scope's inputs in recorded order; return the scopes left unfinalized (P4)."""
    unfinalized: list[int] = []
    scopes = conn.execute(
        sa.text("SELECT id, derivation_id, is_live FROM detector_scopes ORDER BY id")
    ).fetchall()
    for scope_id, derivation_id, is_live in scopes:
        inputs = conn.execute(
            sa.text(
                "SELECT di.seq, di.decision, di.claimed_at, ms.event_id FROM detector_inputs di "
                "JOIN market_snapshots ms ON ms.id = di.market_snapshot_id "
                "WHERE di.scope_id = :s ORDER BY di.seq"
            ),
            {"s": scope_id},
        ).fetchall()
        for seq, decision, claimed_at, snapshot_event in inputs:
            if decision == "qualifying":
                found = conn.execute(
                    sa.text(
                        "SELECT id, event_id, canonical_outcome_id, statistic, threshold_ref "
                        "FROM discrepancies WHERE scope_id = :s AND seq = :q"
                    ),
                    {"s": scope_id, "q": seq},
                ).fetchone()
                if found is None:
                    continue  # no recorded outcome to attach; nothing is invented
                did, event_id, outcome_id, statistic, threshold_ref = found
                episode = _scalar(
                    conn,
                    "SELECT id FROM episodes WHERE scope_id = :s AND event_id = :e "
                    "AND canonical_outcome_id = :o AND state = 'open'",
                    s=scope_id,
                    e=event_id,
                    o=outcome_id,
                )
                if episode is None:
                    episode = _scalar(
                        conn,
                        "INSERT INTO episodes (scope_id, event_id, canonical_outcome_id, is_live, "
                        "state, opened_at, opened_seq, threshold_ref, screening_label) "
                        "VALUES (:s, :e, :o, :live, 'open', :at, :q, :ref, 'experimental') "
                        "RETURNING id",
                        s=scope_id,
                        e=event_id,
                        o=outcome_id,
                        live=is_live,
                        at=claimed_at,
                        q=seq,
                        ref=threshold_ref,
                    )
                    conn.execute(
                        sa.text(
                            "INSERT INTO episode_revisions (episode_id, revision, created_at, "
                            "created_seq, reason, policy_ref, statistic) "
                            "VALUES (:ep, 1, :at, :q, 'episode_opened', :p, :st)"
                        ),
                        {
                            "ep": episode,
                            "at": claimed_at,
                            "q": seq,
                            "p": REVISION_POLICY_REF,
                            "st": statistic,
                        },
                    )
                else:
                    conn.execute(
                        sa.text("UPDATE episodes SET consecutive_below = 0 WHERE id = :ep"),
                        {"ep": episode},
                    )
                conn.execute(
                    sa.text(
                        "UPDATE discrepancies SET episode_id = :ep, episode_revision = 1 WHERE id = :d"
                    ),
                    {"ep": episode, "d": did},
                )
            elif decision == "no_discrepancy":
                # Per outcome, as online: only outcomes with two or more distinct venues in the
                # recorded comparison set advance. Under a no_discrepancy decision every such
                # outcome was below threshold, so the stored evidence suffices.
                conn.execute(
                    sa.text(
                        "UPDATE episodes SET consecutive_below = consecutive_below + 1, "
                        "state = CASE WHEN consecutive_below + 1 >= :n THEN 'closed' ELSE state END, "
                        "closed_at = CASE WHEN consecutive_below + 1 >= :n THEN :at END, "
                        "closed_seq = CASE WHEN consecutive_below + 1 >= :n THEN :q END, "
                        "close_reason = CASE WHEN consecutive_below + 1 >= :n "
                        "  THEN 'below_threshold_three_cycles' END "
                        "WHERE scope_id = :s AND event_id = :e AND state = 'open' "
                        "AND canonical_outcome_id IN (SELECT iq.canonical_outcome_id "
                        "  FROM detector_input_quotes iq WHERE iq.scope_id = :s AND iq.seq = :q "
                        "  GROUP BY iq.canonical_outcome_id "
                        "  HAVING count(DISTINCT iq.venue_id) >= 2)"
                    ),
                    {
                        "n": CLOSE_AFTER,
                        "at": claimed_at,
                        "q": seq,
                        "s": scope_id,
                        "e": snapshot_event,
                    },
                )
            # insufficient_coverage and detection_error: no effect at all (§3.3)

        # P4: finalize only when the normal finalizer's anti-join is empty.
        unprocessed = _scalar(
            conn,
            "SELECT count(*) FROM market_snapshots ms WHERE ms.derivation_id = :d "
            "AND NOT EXISTS (SELECT 1 FROM detector_inputs di WHERE di.scope_id = :s "
            "AND di.market_snapshot_id = ms.id)",
            d=derivation_id,
            s=scope_id,
        )
        if unprocessed:
            unfinalized.append(scope_id)
            continue
        last_seq = (
            _scalar(
                conn, "SELECT last_seq FROM detector_checkpoints WHERE scope_id = :s", s=scope_id
            )
            or 0
        )
        closed = conn.execute(
            sa.text(
                "UPDATE episodes SET state = 'closed', closed_at = greatest(now(), opened_at), "
                "closed_seq = greatest(:q, opened_seq), close_reason = 'scope_finalized' "
                "WHERE scope_id = :s AND state = 'open'"
            ),
            {"q": last_seq, "s": scope_id},
        ).rowcount
        conn.execute(
            sa.text(
                "INSERT INTO detector_scope_finalizations "
                "(scope_id, finalized_at, last_seq_at_finalize, episodes_closed) "
                "VALUES (:s, now(), :q, :c)"
            ),
            {"s": scope_id, "q": last_seq, "c": closed},
        )
    return unfinalized


def upgrade() -> None:
    conn = op.get_bind()
    _preflight(conn)  # aborts before any DDL if P1-P3 fail
    _ddl()
    op.execute("DROP TRIGGER discrepancies_immutable ON discrepancies")
    unfinalized = _replay(conn)
    if unfinalized:
        # Recorded, not silently finalized: these scopes keep their episodes open (P4).
        logging.getLogger("alembic.runtime.migration").warning(
            "P4: scopes left unfinalized with unprocessed snapshots: %s",
            ", ".join(map(str, unfinalized)),
        )
    op.execute("ALTER TABLE discrepancies ALTER COLUMN episode_id SET NOT NULL")
    op.execute("ALTER TABLE discrepancies ALTER COLUMN episode_revision SET NOT NULL")
    op.execute(
        "ALTER TABLE discrepancies ADD CONSTRAINT fk_discrepancies_episode_scope "
        "FOREIGN KEY (episode_id, scope_id) REFERENCES episodes (id, scope_id) ON DELETE RESTRICT"
    )
    op.execute(
        "ALTER TABLE discrepancies ADD CONSTRAINT fk_discrepancies_episode_revision "
        "FOREIGN KEY (episode_id, episode_revision) "
        "REFERENCES episode_revisions (episode_id, revision) ON DELETE RESTRICT"
    )
    op.execute(
        "CREATE TRIGGER discrepancies_immutable BEFORE UPDATE OR DELETE ON discrepancies "
        "FOR EACH ROW EXECUTE FUNCTION forbid_detector_mutation()"
    )
    nulls = _scalar(
        conn,
        "SELECT count(*) FROM discrepancies WHERE episode_id IS NULL OR episode_revision IS NULL",
    )
    if nulls:
        raise BackfillPreflightError(f"{nulls} discrepancies were left without an episode binding")


def downgrade() -> None:
    op.execute("DROP TRIGGER discrepancies_immutable ON discrepancies")
    op.execute("ALTER TABLE discrepancies DROP CONSTRAINT fk_discrepancies_episode_revision")
    op.execute("ALTER TABLE discrepancies DROP CONSTRAINT fk_discrepancies_episode_scope")
    op.execute("ALTER TABLE discrepancies DROP COLUMN episode_revision")
    op.execute("ALTER TABLE discrepancies DROP COLUMN episode_id")
    op.execute(
        "CREATE TRIGGER discrepancies_immutable BEFORE UPDATE OR DELETE ON discrepancies "
        "FOR EACH ROW EXECUTE FUNCTION forbid_detector_mutation()"
    )
    op.execute("DROP TRIGGER detector_inputs_zz_not_finalized ON detector_inputs")
    op.execute("DROP FUNCTION refuse_finalized_scope_input()")
    for table in ("detector_scope_finalizations", "episode_revisions"):
        op.execute(f"DROP TRIGGER {table}_immutable ON {table}")
    op.execute("DROP TRIGGER episodes_close_gated ON episodes")
    op.execute("DROP FUNCTION guard_episode_update()")
    for table in ("detector_scope_finalizations", "episode_revisions", "episodes"):
        op.execute(f"DROP TABLE {table}")
