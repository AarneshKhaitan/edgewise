"""Wave 3 feed health (WAVE-03-ACCEPTANCE §4). H-1, H-1b and H-2 are the specification and were
written before the evaluator; the rest follow in this module.

Evaluations take an explicit instant: the clock is frozen per step and NOTHING is inserted between
steps, so a transition can only come from elapsed time (§4.1).
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("MON-01", "VAL-02", level="foundation"),
]

POLICY = Path(__file__).resolve().parents[5] / "config" / "wave3" / "health-policy-v1.json"
T = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
EPS = timedelta(milliseconds=1)


def _venue(conn, slug="kalshi"):
    return conn.execute("SELECT id, provider_id FROM venues WHERE slug=%s", (slug,)).fetchone()


def open_session(conn, opened_at):
    sid = rows.new_session(conn, "planned")
    conn.execute(
        "UPDATE collection_sessions SET planned_start=%s, planned_end=%s WHERE id=%s",
        (opened_at - timedelta(minutes=1), opened_at + timedelta(hours=2), sid),
    )
    rows.advance(conn, sid, "active", opened_at=opened_at)
    return sid


def success(conn, sid, venue_slug, at):
    venue_id, provider_id = _venue(conn, venue_slug)
    attempt = conn.execute(
        "INSERT INTO poll_attempts (session_id, provider_id, venue_id, requested_at, request_digest) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (
            sid,
            provider_id,
            venue_id,
            at - timedelta(milliseconds=300),
            rows.sha(f"{sid}-{at}".encode()),
        ),
    ).fetchone()[0]
    rows.new_result(conn, attempt, sid, "ok", completed_at=at)
    rows.new_response(conn, attempt, sid, received_at=at)
    return attempt


def seal(conn, sid, at):
    rows.advance(conn, sid, "closing", closed_at=at)
    rows.advance(conn, sid, "draining")
    rows.advance(conn, sid, "sealed", sealed_at=at)


def evaluate(conn, at, venue_slug="kalshi"):
    from app.health.evaluator import evaluate_venue, load_health_policy

    return evaluate_venue(conn, _venue(conn, venue_slug)[0], at, load_health_policy(POLICY))


def _events(conn, venue_slug="kalshi"):
    return [
        r
        for r in conn.execute(
            "SELECT from_state, to_state, reason FROM feed_health_events "
            "WHERE venue_id=%s ORDER BY id",
            (_venue(conn, venue_slug)[0],),
        ).fetchall()
    ]


@pytest.mark.xfail(strict=True, reason="specification written before the evaluator")
def test_h1_a_failed_feed_degrades_then_goes_down_with_no_event_inserted(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        success(conn, sid, "kalshi", T + timedelta(seconds=5))
        states = [evaluate(conn, T + timedelta(seconds=s)) for s in (10, 60, 100, 139, 200, 900)]
        assert states == ["up", "up", "degraded", "degraded", "down", "down"]
        assert _events(conn) == [
            (None, "up", "first_evaluation"),
            ("up", "degraded", "elapsed_time"),
            ("degraded", "down", "elapsed_time"),
        ]


@pytest.mark.xfail(strict=True, reason="specification written before the evaluator")
@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (timedelta(seconds=70), "up"),
        (timedelta(seconds=70) + EPS, "degraded"),
        (timedelta(seconds=140), "degraded"),
        (timedelta(seconds=140) + EPS, "down"),
    ],
    ids=["70", "70+e", "140", "140+e"],
)
def test_h1b_boundaries_are_inclusive_as_the_table_states(database_at, age, expected):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        success(conn, sid, "kalshi", T + timedelta(seconds=1))
        assert evaluate(conn, T + timedelta(seconds=1) + age) == expected


@pytest.mark.xfail(strict=True, reason="specification written before the evaluator")
def test_h2_a_new_session_starts_unknown_and_recovers_to_up(database_at):
    """The §4.5 latch: asserting the reset alone is what the broken evaluator does correctly."""
    with connect(database_at("head"), autocommit=True) as conn:
        first = open_session(conn, T)
        success(conn, first, "kalshi", T + timedelta(seconds=5))
        assert evaluate(conn, T + timedelta(seconds=300)) == "down"
        seal(conn, first, T + timedelta(seconds=310))
        second = open_session(conn, T + timedelta(minutes=10))
        start = T + timedelta(minutes=10, seconds=1)
        assert evaluate(conn, start) == "unknown"  # prior down does not leak
        assert evaluate(conn, start + timedelta(seconds=5)) == "unknown"  # and stays put, no latch
        success(conn, second, "kalshi", start + timedelta(seconds=10))
        assert evaluate(conn, start + timedelta(seconds=11)) == "up"  # recovery
        projection = conn.execute(
            "SELECT session_id, state FROM feed_health_state WHERE venue_id=%s",
            (_venue(conn)[0],),
        ).fetchone()
        assert projection == (second, "up")
