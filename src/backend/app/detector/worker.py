"""Transactional anti-join detector worker (no Redis/latest-price dependency)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

import psycopg

from app.detector.episodes import apply_episode_decision, take_detector_lock
from app.detector.statistic import evaluate_batch, evaluate_live
from app.explain.orchestration import LiveJobRefs, queue_live_job


@dataclass(frozen=True)
class DetectorConfig:
    scope_key: str
    derivation_id: int
    run_id: int | None = None
    batch_size: int = 100
    threshold: Decimal = Decimal("0.05")
    threshold_ref: str = "wave2-configured-v1"
    detector_method: str = "cross-venue-range-v1"
    expected_derivation_mode: str | None = None
    # Versioned B2 policy (seconds). None keeps the pre-policy behaviour for existing scopes.
    freshness_seconds: Decimal | None = None
    alignment_seconds: Decimal | None = None
    # Automatic explanation (revision 2.13): set only by the live detector. None queues nothing.
    explain: LiveJobRefs | None = None


def _queue_if_new(conn, episode_id: int, revision: int, seq: int, refs: LiveJobRefs) -> None:
    """Queue a job only for a revision THIS input produced: never for an older episode."""
    created = conn.execute(
        "SELECT created_at FROM episode_revisions WHERE episode_id = %s AND revision = %s "
        "AND created_seq = %s",
        (episode_id, revision, seq),
    ).fetchone()
    if created is not None:
        queue_live_job(conn, episode_id, revision, created[0], refs)


POLICY_EXCLUDED_REASON = "fewer than two venue observations within the freshness/alignment policy"


def _apply_policy(conn: psycopg.Connection, config: DetectorConfig, snapshot_id: int, rows):
    """Keep comparison quotes received within the policy windows of the evaluated snapshot."""
    if config.freshness_seconds is None and config.alignment_seconds is None:
        return rows, False
    reference = conn.execute(
        "SELECT received_ts FROM market_snapshots WHERE id=%s", (snapshot_id,)
    ).fetchone()[0]
    kept = []
    for row in rows:
        offset = Decimal(str((reference - row[6]).total_seconds()))
        if config.freshness_seconds is not None and offset > config.freshness_seconds:
            continue
        if config.alignment_seconds is not None and abs(offset) > config.alignment_seconds:
            continue
        kept.append(row)
    return kept, len(kept) != len(rows)


def _evidence(conn: psycopg.Connection, scope_id: int, seq: int, snapshot_id: int):
    """Latest-per-venue comparison among inputs already consumed in this scope, plus this input."""
    return conn.execute(
        """
        WITH consumed AS (
          SELECT di.seq, ms.id snapshot_id FROM detector_inputs di
          JOIN market_snapshots ms ON ms.id=di.market_snapshot_id
          WHERE di.scope_id=%s AND di.seq < %s
          UNION ALL SELECT %s, %s
        ), ranked AS (
          SELECT q.canonical_outcome_id, ms.event_id, ms.venue_id, ms.id snapshot_id,
                 dq.implied_probability, ms.provider_ts, ms.received_ts,
                 -- Approved quote-order key: a late, older provider quote is still claimed and
                 -- recorded, but never displaces the venue's newer quote in a comparison.
                 row_number() OVER (
                   PARTITION BY q.canonical_outcome_id, ms.venue_id
                   ORDER BY (ms.provider_ts IS NOT NULL) DESC,
                            coalesce(ms.provider_ts, 'epoch'::timestamptz) DESC,
                            ms.received_ts DESC, ms.id DESC
                 ) rn
          FROM consumed c JOIN market_snapshots ms ON ms.id=c.snapshot_id
          JOIN derived_quotes dq ON dq.market_snapshot_id=ms.id
          JOIN outcome_quotes q ON q.market_snapshot_id=dq.market_snapshot_id
                                AND q.canonical_outcome_id=dq.canonical_outcome_id
          WHERE ms.outcome_set_state='complete'
        )
        SELECT canonical_outcome_id, event_id, venue_id, snapshot_id,
               implied_probability, provider_ts, received_ts
        FROM ranked WHERE rn=1 ORDER BY canonical_outcome_id, venue_id
        """,
        (scope_id, seq, seq, snapshot_id),
    ).fetchall()


def _snapshot_event(conn: psycopg.Connection, snapshot_id: int) -> int:
    return conn.execute(
        "SELECT event_id FROM market_snapshots WHERE id=%s", (snapshot_id,)
    ).fetchone()[0]


def consume_batch(database_url: str, config: DetectorConfig, *, now=None) -> dict:
    """Create/resolve+lock scope, anti-join discovery and exactly-once claims in one transaction."""
    if (
        config.batch_size < 1
        or not config.threshold.is_finite()
        or config.threshold < 0
        or not config.threshold_ref.strip()
        or any(
            value is not None and (not value.is_finite() or value <= 0)
            for value in (config.freshness_seconds, config.alignment_seconds)
        )
    ):
        raise ValueError(
            "batch_size and threshold_ref must be valid; threshold must be non-negative"
        )
    stamp = now or datetime.now(UTC)
    with psycopg.connect(database_url) as conn, conn.transaction():
        # Path 73: shared detector lock before any scope or checkpoint can be created, so a
        # backfill holding it exclusively sees no new scope appear (Wave 3 §3.8).
        take_detector_lock(conn)
        derivation = conn.execute(
            "SELECT mode FROM session_derivations WHERE id=%s", (config.derivation_id,)
        ).fetchone()
        if derivation is None:
            raise LookupError(f"derivation {config.derivation_id} does not exist")
        if (
            config.expected_derivation_mode is not None
            and derivation[0] != config.expected_derivation_mode
        ):
            raise ValueError("detector scope is not bound to the configured derivation mode")
        evaluate = evaluate_live if derivation[0] == "live" else evaluate_batch
        conn.execute(
            "INSERT INTO detector_scopes(scope_key, derivation_id, run_id, created_at) "
            "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (config.scope_key, config.derivation_id, config.run_id, stamp),
        )
        scope = conn.execute(
            "SELECT id, is_live FROM detector_scopes WHERE scope_key=%s AND derivation_id=%s "
            "AND run_id IS NOT DISTINCT FROM %s",
            (config.scope_key, config.derivation_id, config.run_id),
        ).fetchone()
        if scope is None:
            raise RuntimeError("detector scope creation was not observable")
        scope_id, scope_is_live = scope
        conn.execute(
            "INSERT INTO detector_checkpoints(scope_id,last_seq,epoch,updated_at) "
            "VALUES (%s,0,0,%s) ON CONFLICT(scope_id) DO NOTHING",
            (scope_id, stamp),
        )
        checkpoint = conn.execute(
            "SELECT last_seq FROM detector_checkpoints WHERE scope_id=%s FOR UPDATE", (scope_id,)
        ).fetchone()[0]
        snapshots = conn.execute(
            "SELECT ms.id FROM market_snapshots ms WHERE ms.derivation_id=%s "
            "AND NOT EXISTS (SELECT 1 FROM detector_inputs di WHERE di.scope_id=%s "
            "AND di.market_snapshot_id=ms.id) ORDER BY ms.id LIMIT %s",
            (config.derivation_id, scope_id, config.batch_size),
        ).fetchall()
        for (snapshot_id,) in snapshots:
            seq = checkpoint + 1
            comparison_rows, filtered = _apply_policy(
                conn, config, snapshot_id, _evidence(conn, scope_id, seq, snapshot_id)
            )
            evaluation = evaluate(comparison_rows, config.threshold)
            decision, reason, best = evaluation
            if filtered and decision == "insufficient_coverage":
                reason = POLICY_EXCLUDED_REASON
            conn.execute(
                "INSERT INTO detector_inputs(scope_id,seq,market_snapshot_id,derivation_id,decision,decision_reason,claimed_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (scope_id, seq, snapshot_id, config.derivation_id, decision, reason, stamp),
            )
            # Persist the complete comparison set for every decision. Qualifying-only
            # discrepancy_quotes are the public finding; these rows are the atomic audit input.
            for quote in comparison_rows:
                (
                    outcome_id,
                    _,
                    venue_id,
                    compared_snapshot,
                    probability,
                    provider_ts,
                    received_ts,
                ) = quote
                conn.execute(
                    "INSERT INTO detector_input_quotes "
                    "(scope_id,seq,venue_id,market_snapshot_id,canonical_outcome_id,implied_probability,provider_ts,received_ts) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        scope_id,
                        seq,
                        venue_id,
                        compared_snapshot,
                        outcome_id,
                        probability,
                        provider_ts,
                        received_ts,
                    ),
                )
            binding = apply_episode_decision(
                conn,
                decision=decision,
                scope_id=scope_id,
                is_live=scope_is_live,
                seq=seq,
                snapshot_event_id=_snapshot_event(conn, snapshot_id),
                best=best,
                stamp=stamp,
                threshold_ref=config.threshold_ref,
                comparison_rows=comparison_rows,
                threshold=config.threshold,
            )
            if decision == "qualifying":
                statistic, outcome_id, event_id, compared = best
                episode_id, revision = binding
                if config.explain is not None and scope_is_live and config.run_id is None:
                    _queue_if_new(conn, episode_id, revision, seq, config.explain)
                cur = conn.execute(
                    # observed_at: when the qualifying snapshot reached EDGEWISE (market time);
                    # detected_at: when this decision was made (processing time) -- rev 2.14.
                    "INSERT INTO discrepancies(scope_id,seq,event_id,canonical_outcome_id,statistic,detector_method,threshold_ref,screening_label,detected_at,is_live,episode_id,episode_revision,observed_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,'experimental',%s,%s,%s,%s,"
                    "(SELECT received_ts FROM market_snapshots WHERE id=%s)) RETURNING id",
                    (
                        scope_id,
                        seq,
                        event_id,
                        outcome_id,
                        statistic,
                        config.detector_method,
                        config.threshold_ref,
                        stamp,
                        config.run_id is None,
                        episode_id,
                        revision,
                        snapshot_id,
                    ),
                )
                discrepancy_id = cur.fetchone()[0]
                for quote in compared:
                    _, _, venue, compared_snapshot, probability, provider_ts, received_ts = quote
                    conn.execute(
                        "INSERT INTO discrepancy_quotes(discrepancy_id,venue_id,market_snapshot_id,canonical_outcome_id,implied_probability,provider_ts,received_ts) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (
                            discrepancy_id,
                            venue,
                            compared_snapshot,
                            outcome_id,
                            probability,
                            provider_ts,
                            received_ts,
                        ),
                    )
            conn.execute(
                "UPDATE detector_checkpoints SET last_seq=%s,epoch=epoch+1,updated_at=%s WHERE scope_id=%s",
                (seq, stamp, scope_id),
            )
            checkpoint = seq
    return {"scope_id": scope_id, "claimed": len(snapshots), "last_seq": checkpoint}
