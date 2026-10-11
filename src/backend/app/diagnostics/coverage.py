"""Offline coverage diagnosis of a sealed session (WAVE-03-ACCEPTANCE §6, C-1, C-2).

Four hypotheses about `insufficient_coverage`, each measured independently against stored rows.
Read-only: the connection is set READ ONLY, no provider is called, and no policy constant is
changed. The alignment sweep is reported, not adopted — retuning is a B2 revision.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

SWEEP_SECONDS = (15, 20, 30, 45)


def _rows(conn, sql: str, params: tuple = ()) -> list[tuple]:
    return conn.execute(sql, params).fetchall()


def c_h1_timestamp_basis(conn, *, derivation_id: int, scope_id: int) -> dict[str, Any]:
    per_venue = {
        slug: {"snapshots": total, "with_provider_ts": with_ts, "ordering_basis": {}}
        for slug, total, with_ts in _rows(
            conn,
            "SELECT v.slug, count(*), count(ms.provider_ts) FROM market_snapshots ms "
            "JOIN venues v ON v.id=ms.venue_id WHERE ms.derivation_id=%s GROUP BY 1 ORDER BY 1",
            (derivation_id,),
        )
    }
    for slug, basis, n in _rows(
        conn,
        "SELECT v.slug, ms.ordering_basis, count(*) FROM market_snapshots ms "
        "JOIN venues v ON v.id=ms.venue_id WHERE ms.derivation_id=%s GROUP BY 1,2",
        (derivation_id,),
    ):
        per_venue[slug]["ordering_basis"][basis] = n
    # Each insufficient decision: the evaluated snapshot's basis against the basis of every other
    # venue's snapshot for the same event in the derivation.
    mixed = _rows(
        conn,
        "SELECT count(*) FILTER (WHERE EXISTS (SELECT 1 FROM market_snapshots o "
        "  WHERE o.derivation_id=ms.derivation_id AND o.event_id=ms.event_id "
        "  AND o.venue_id<>ms.venue_id AND o.ordering_basis<>ms.ordering_basis)), count(*) "
        "FROM detector_inputs di JOIN market_snapshots ms ON ms.id=di.market_snapshot_id "
        "WHERE di.scope_id=%s AND di.decision='insufficient_coverage'",
        (scope_id,),
    )[0]
    return {
        "hypothesis": "Timestamp basis: Kalshi books carry no provider timestamp, Polymarket does",
        "per_venue": per_venue,
        "insufficient_decisions": mixed[1],
        "insufficient_decisions_involving_a_mixed_basis_pair": mixed[0],
    }


def _alignment_offsets(conn, *, scope_id: int) -> list[dict[str, Any]]:
    """Per decision: the offset to the other venue's latest already-consumed snapshot of the
    same event, under the approved quote-order key — what the detector could compare against."""
    return [
        {
            "seq": seq,
            "venue": venue,
            "decision": decision,
            "received_offset_s": None if offset is None else float(offset),
            "provider_offset_s": None if p_offset is None else float(p_offset),
        }
        for seq, venue, decision, offset, p_offset in _rows(
            conn,
            """
            SELECT di.seq, v.slug, di.decision,
                   extract(epoch FROM ms.received_ts - other.received_ts),
                   extract(epoch FROM ms.provider_ts - other.provider_ts)
              FROM detector_inputs di
              JOIN market_snapshots ms ON ms.id = di.market_snapshot_id
              JOIN venues v ON v.id = ms.venue_id
              LEFT JOIN LATERAL (
                SELECT o.received_ts, o.provider_ts FROM detector_inputs pi
                  JOIN market_snapshots o ON o.id = pi.market_snapshot_id
                 WHERE pi.scope_id = di.scope_id AND pi.seq < di.seq
                   AND o.event_id = ms.event_id AND o.venue_id <> ms.venue_id
                   AND o.outcome_set_state = 'complete'
                 ORDER BY (o.provider_ts IS NOT NULL) DESC,
                          coalesce(o.provider_ts, 'epoch'::timestamptz) DESC,
                          o.received_ts DESC, o.id DESC
                 LIMIT 1) other ON true
             WHERE di.scope_id = %s ORDER BY di.seq
            """,
            (scope_id,),
        )
    ]


def c_h2_alignment(
    conn, *, scope_id: int, alignment_s: float, freshness_s: float
) -> dict[str, Any]:
    offsets = _alignment_offsets(conn, scope_id=scope_id)
    measured = [o for o in offsets if o["received_offset_s"] is not None]
    deltas = sorted(abs(o["received_offset_s"]) for o in measured)

    def admitted(window: float) -> int:
        return sum(
            1
            for o in measured
            if abs(o["received_offset_s"]) <= window and o["received_offset_s"] <= freshness_s
        )

    return {
        "hypothesis": "Alignment window: 15 s against a 30 s cadence may rarely admit two venues",
        "decisions": len(offsets),
        "decisions_with_no_other_venue_seen_yet": len(offsets) - len(measured),
        "received_offset_seconds": {
            "min": deltas[0] if deltas else None,
            "median": deltas[len(deltas) // 2] if deltas else None,
            "max": deltas[-1] if deltas else None,
        },
        "provider_ts_offsets_available": sum(o["provider_offset_s"] is not None for o in measured),
        "fraction_inside_approved_window": (
            round(admitted(alignment_s) / len(measured), 4) if measured else None
        ),
        "sensitivity_reported_not_adopted": {
            f"{w}s": {"comparable_decisions": admitted(w), "of": len(measured)}
            for w in SWEEP_SECONDS
        },
        "approved_alignment_seconds_unchanged": alignment_s,
    }


def c_h3_incomplete_books(conn, *, derivation_id: int) -> dict[str, Any]:
    rows = _rows(
        conn,
        "SELECT v.slug, md.provider_market_key FROM market_derivations md "
        "JOIN venues v ON v.id=md.venue_id WHERE md.derivation_id=%s "
        "AND md.exclusion_reason='incomplete_outcome_set' ORDER BY 1,2",
        (derivation_id,),
    )
    return {
        "hypothesis": "Incomplete books: the incomplete_outcome_set exclusions remove one side",
        "exclusions": len(rows),
        "by_venue": dict(Counter(slug for slug, _ in rows)),
        "by_market": dict(Counter(key for _, key in rows)),
        "clustered_on_one_venue": len({slug for slug, _ in rows}) <= 1,
    }


def c_h4_cadence_asymmetry(conn, *, session_id: int, derivation_id: int) -> dict[str, Any]:
    per_venue = {}
    for slug, responses, accounted, snapshots, excluded in _rows(
        conn,
        "SELECT v.slug, "
        "(SELECT count(*) FROM poll_responses r WHERE r.session_id=%s AND r.venue_id=v.id), "
        "(SELECT count(*) FROM market_derivations md WHERE md.derivation_id=%s AND md.venue_id=v.id), "
        "(SELECT count(*) FROM market_snapshots ms WHERE ms.derivation_id=%s AND ms.venue_id=v.id), "
        "(SELECT count(*) FROM market_derivations md WHERE md.derivation_id=%s AND md.venue_id=v.id "
        " AND md.status='excluded') FROM venues v ORDER BY v.slug",
        (session_id, derivation_id, derivation_id, derivation_id),
    ):
        per_venue[slug] = {
            "responses": responses,
            "markets_accounted": accounted,
            "markets_per_response": round(accounted / responses, 3) if responses else None,
            "snapshots": snapshots,
            "snapshots_per_response": round(snapshots / responses, 3) if responses else None,
            "markets_excluded": excluded,
        }
    return {
        "hypothesis": "Snapshot cadence asymmetry: batch shape or lost markets",
        "per_venue": per_venue,
    }


def diagnose(
    conn,
    *,
    session_id: int,
    derivation_id: int,
    scope_id: int,
    alignment_s: float,
    freshness_s: float,
) -> dict[str, Any]:
    conn.execute("SET TRANSACTION READ ONLY")
    return {
        "report_type": "Wave 3 coverage diagnosis (C-1, C-2)",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": {"session_id": session_id, "derivation_id": derivation_id, "scope_id": scope_id},
        "provider_calls": 0,
        "tuning_applied": False,
        "C-H1": c_h1_timestamp_basis(conn, derivation_id=derivation_id, scope_id=scope_id),
        "C-H2": c_h2_alignment(
            conn, scope_id=scope_id, alignment_s=alignment_s, freshness_s=freshness_s
        ),
        "C-H3": c_h3_incomplete_books(conn, derivation_id=derivation_id),
        "C-H4": c_h4_cadence_asymmetry(conn, session_id=session_id, derivation_id=derivation_id),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only coverage diagnosis of a sealed session")
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--session", type=int, required=True)
    parser.add_argument("--derivation", type=int, required=True)
    parser.add_argument("--scope", type=int, required=True)
    parser.add_argument(
        "--policy", type=Path, required=True, help="approved live policy (read only)"
    )
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.report.exists():
        raise SystemExit("report exists; choose a new path")
    values = json.loads(args.policy.read_text(encoding="utf-8"))["values"]
    with psycopg.connect(args.database_url) as conn, conn.transaction():
        report = diagnose(
            conn,
            session_id=args.session,
            derivation_id=args.derivation,
            scope_id=args.scope,
            alignment_s=float(values["alignment_seconds"]),
            freshness_s=float(values["freshness_seconds"]),
        )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: report[k] for k in ("C-H3", "C-H4")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
