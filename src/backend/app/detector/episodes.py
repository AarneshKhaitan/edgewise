"""Episode transitions over durably ordered detector decisions (WAVE-03-ACCEPTANCE §3.3–3.6).

An episode aggregates decisions already recorded; it is not a second detection path. The rules:

- ``qualifying`` opens an episode for ``(scope, event, outcome)`` with revision 1, or resets the
  open episode's ``consecutive_below``; the discrepancy row references the current revision.
- ``no_discrepancy`` advances ``consecutive_below`` for the snapshot's event's open episodes and
  closes at three comparable cycles (``below_threshold_three_cycles``).
- ``insufficient_coverage`` and ``detection_error`` have no effect at all: absence of evidence is
  not evidence of resolution (DET-01, VAL-02).

No further revision is created until B17 records a material-change rule, so every episode has
exactly one revision in Wave 3. A closed episode is never changed; a later qualifying decision
opens a new episode.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

import psycopg

CLOSE_AFTER = 3
REVISION_POLICY_REF = "b17-deferred-single-revision"
DETECTOR_ADVISORY_KEY = 7265000301  # the migration takes it exclusive, every worker shared


def take_detector_lock(conn: psycopg.Connection) -> None:
    """Shared, transaction-scoped: waits while a backfill holds the key exclusively (path 73)."""
    conn.execute("SELECT pg_advisory_xact_lock_shared(%s)", (DETECTOR_ADVISORY_KEY,))


def record_qualifying(
    conn: psycopg.Connection,
    *,
    scope_id: int,
    is_live: bool,
    seq: int,
    event_id: int,
    outcome_id: int,
    statistic: Decimal,
    stamp: datetime,
    threshold_ref: str,
) -> tuple[int, int]:
    """Return ``(episode_id, revision)`` for a qualifying decision, opening an episode if none."""
    row = conn.execute(
        "SELECT id FROM episodes WHERE scope_id=%s AND event_id=%s AND canonical_outcome_id=%s "
        "AND state='open' FOR UPDATE",
        (scope_id, event_id, outcome_id),
    ).fetchone()
    if row is None:
        episode_id = conn.execute(
            "INSERT INTO episodes (scope_id, event_id, canonical_outcome_id, is_live, state, "
            "opened_at, opened_seq, threshold_ref, screening_label) "
            "VALUES (%s,%s,%s,%s,'open',%s,%s,%s,'experimental') RETURNING id",
            (scope_id, event_id, outcome_id, is_live, stamp, seq, threshold_ref),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO episode_revisions (episode_id, revision, created_at, created_seq, reason, "
            "policy_ref, statistic) VALUES (%s, 1, %s, %s, 'episode_opened', %s, %s)",
            (episode_id, stamp, seq, REVISION_POLICY_REF, statistic),
        )
        return episode_id, 1
    episode_id = row[0]
    conn.execute("UPDATE episodes SET consecutive_below = 0 WHERE id = %s", (episode_id,))
    revision = conn.execute(
        "SELECT max(revision) FROM episode_revisions WHERE episode_id = %s", (episode_id,)
    ).fetchone()[0]
    return episode_id, revision


def comparable_below_outcomes(rows: Sequence[tuple], threshold: Decimal) -> set[int]:
    """Outcomes with their OWN comparable evidence below the threshold: at least two distinct
    venues in the decision's comparison set and a range below ``threshold``.

    ``rows`` have the detector's comparison shape ``(outcome, event, venue, snapshot, p, ...)``.
    An outcome with one venue (or none) is insufficient coverage for that outcome, whatever the
    event-level decision says about its other outcomes.
    """
    by_outcome: dict[int, dict[int, Decimal]] = {}
    for row in rows:
        by_outcome.setdefault(row[0], {})[row[2]] = row[4]
    return {
        outcome
        for outcome, venues in by_outcome.items()
        if len(venues) >= 2 and max(venues.values()) - min(venues.values()) < threshold
    }


def record_below_threshold(
    conn: psycopg.Connection,
    *,
    scope_id: int,
    event_id: int,
    outcome_ids: set[int],
    seq: int,
    stamp: datetime,
) -> None:
    """Advance, and at three close, only the open episodes whose own outcome was comparable and
    below threshold in this decision. Every other open episode is left unchanged."""
    if not outcome_ids:
        return
    conn.execute(
        "UPDATE episodes SET consecutive_below = consecutive_below + 1, "
        "state = CASE WHEN consecutive_below + 1 >= %(n)s THEN 'closed' ELSE state END, "
        "closed_at = CASE WHEN consecutive_below + 1 >= %(n)s THEN %(at)s::timestamptz END, "
        "closed_seq = CASE WHEN consecutive_below + 1 >= %(n)s THEN %(seq)s::bigint END, "
        "close_reason = CASE WHEN consecutive_below + 1 >= %(n)s "
        "  THEN 'below_threshold_three_cycles' END "
        "WHERE scope_id = %(scope)s AND event_id = %(event)s AND state = 'open' "
        "AND canonical_outcome_id = ANY(%(outcomes)s)",
        {
            "n": CLOSE_AFTER,
            "at": stamp,
            "seq": seq,
            "scope": scope_id,
            "event": event_id,
            "outcomes": sorted(outcome_ids),
        },
    )


def apply_episode_decision(
    conn: psycopg.Connection,
    *,
    decision: str,
    scope_id: int,
    is_live: bool,
    seq: int,
    snapshot_event_id: int,
    best: tuple | None,
    stamp: datetime,
    threshold_ref: str,
    comparison_rows: Sequence[tuple] = (),
    threshold: Decimal | None = None,
) -> tuple[int, int] | None:
    """The single §3.3 dispatch used by the detector. Returns the episode binding for a
    qualifying decision, otherwise None.

    Closure is per outcome: ``no_discrepancy`` advances only episodes whose own outcome had at
    least two venues and a below-threshold range in ``comparison_rows``. A qualifying decision
    resets only its qualifying outcome and advances nothing. Coverage gaps and errors change
    nothing. Both rules are reproducible from ``detector_input_quotes`` by the 0015 backfill.
    """
    if decision == "qualifying":
        statistic, outcome_id, event_id, _ = best
        return record_qualifying(
            conn,
            scope_id=scope_id,
            is_live=is_live,
            seq=seq,
            event_id=event_id,
            outcome_id=outcome_id,
            statistic=statistic,
            stamp=stamp,
            threshold_ref=threshold_ref,
        )
    if decision == "no_discrepancy":
        if threshold is None:
            raise ValueError("a no_discrepancy decision needs its threshold to close episodes")
        record_below_threshold(
            conn,
            scope_id=scope_id,
            event_id=snapshot_event_id,
            outcome_ids=comparable_below_outcomes(comparison_rows, threshold),
            seq=seq,
            stamp=stamp,
        )
    return None  # insufficient_coverage, detection_error: absence of evidence


class ScopeNotDrained(RuntimeError):
    """Finalization refused: an eligible snapshot is still unprocessed."""


def finalize_scope(conn: psycopg.Connection, *, scope_id: int, stamp: datetime) -> int:
    """Close a fully processed scope's open episodes as ``scope_finalized`` (§3.6), in the
    caller's transaction. Returns the number of episodes the finalization closed; calling it
    again on a finalized scope returns that recorded number without changing anything."""
    take_detector_lock(conn)
    checkpoint = conn.execute(
        "SELECT c.last_seq, s.derivation_id FROM detector_checkpoints c "
        "JOIN detector_scopes s ON s.id = c.scope_id WHERE c.scope_id = %s FOR UPDATE OF c",
        (scope_id,),
    ).fetchone()
    if checkpoint is None:
        raise LookupError(f"detector scope {scope_id} has no checkpoint")
    last_seq, derivation_id = checkpoint
    # Idempotent: under the same lock, a scope already finalized returns its recorded result and
    # changes nothing (no second row, no episode touched, inputs stay refused by path 64).
    existing = conn.execute(
        "SELECT episodes_closed FROM detector_scope_finalizations WHERE scope_id = %s",
        (scope_id,),
    ).fetchone()
    if existing is not None:
        return existing[0]
    unprocessed = conn.execute(
        "SELECT count(*) FROM market_snapshots ms WHERE ms.derivation_id=%s "
        "AND NOT EXISTS (SELECT 1 FROM detector_inputs di WHERE di.scope_id=%s "
        "AND di.market_snapshot_id=ms.id)",
        (derivation_id, scope_id),
    ).fetchone()[0]
    if unprocessed:
        raise ScopeNotDrained(f"{unprocessed} eligible snapshots are unprocessed")
    closed = conn.execute(
        "UPDATE episodes SET state='closed', closed_at=greatest(%s, opened_at), "
        "closed_seq=greatest(%s, opened_seq), close_reason='scope_finalized' "
        "WHERE scope_id=%s AND state='open'",
        (stamp, last_seq, scope_id),
    ).rowcount
    conn.execute(
        "INSERT INTO detector_scope_finalizations "
        "(scope_id, finalized_at, last_seq_at_finalize, episodes_closed) VALUES (%s,%s,%s,%s)",
        (scope_id, stamp, last_seq, closed),
    )
    return closed
