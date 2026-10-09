"""Revision 0002: the shape of collection_sessions, asserted at that revision (not at head).

Transitions and terminal immutability are 0004's job; here, the CHECKs that see a single row.
"""

import psycopg
import pytest

from tests.support.db import connect, run_alembic, tables

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", level="foundation"),
]

T0, T1, T2 = "2026-10-09T08:00Z", "2026-10-09T09:00Z", "2026-10-09T09:01Z"


def row(**cols):
    """Column overrides for one session row."""
    return cols


@pytest.fixture(scope="module")
def url(database_at) -> str:
    return database_at("0002_collection_sessions")


def _insert(url: str, **cols) -> int:
    """Insert one session row with the given overrides and return its id."""
    values = {"state": "planned", "planned_start": T0, "planned_end": T1}
    values.update(cols)
    names = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    with connect(url, autocommit=True) as conn:
        return conn.execute(
            f"INSERT INTO collection_sessions ({names}) VALUES ({marks}) RETURNING id",
            list(values.values()),
        ).fetchone()[0]


def test_schema_at_this_revision_is_exactly_sessions(url):
    assert tables(url) == {"alembic_version", "collection_sessions"}


def test_round_trip_twice(database_at):
    url = database_at("base")
    for _ in range(2):
        run_alembic(url, "upgrade", "0002_collection_sessions")
        assert "collection_sessions" in tables(url)
        run_alembic(url, "downgrade", "0001_baseline")
        assert "collection_sessions" not in tables(url)


def test_is_sealed_is_generated_from_state(url):
    sid = _insert(url)
    with connect(url, autocommit=True) as conn:
        row = conn.execute("SELECT is_sealed FROM collection_sessions WHERE id=%s", (sid,))
        assert row.fetchone() == (False,)
        with pytest.raises(psycopg.errors.GeneratedAlways):
            conn.execute("UPDATE collection_sessions SET is_sealed = true WHERE id=%s", (sid,))
    sealed = _insert(
        url, state="sealed", drain_outcome="complete", opened_at=T0, closed_at=T1, sealed_at=T2
    )
    with connect(url, autocommit=True) as conn:
        row = conn.execute("SELECT is_sealed FROM collection_sessions WHERE id=%s", (sealed,))
        assert row.fetchone() == (True,)


def test_unique_id_is_sealed_exists_as_the_wave_4_foreign_key_target(url):
    with connect(url, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid='collection_sessions'::regclass AND contype='u'"
        ).fetchall()
    assert ("UNIQUE (id, is_sealed)",) in rows


# Required and forbidden fields per state, Record 3.4. Each must be refused.
REFUSED = {
    "window reversed": row(planned_end="2026-10-09T07:00Z"),
    "unknown state": row(state="open"),
    "planned with opened_at": row(opened_at=T0),
    "planned with drain_outcome": row(drain_outcome="complete"),
    "planned with failure_reason": row(failure_reason="x"),
    "active without opened_at": row(state="active"),
    "active with closed_at": row(state="active", opened_at=T0, closed_at=T1),
    "closing without closed_at": row(state="closing", opened_at=T0),
    "closing with sealed_at": row(state="closing", opened_at=T0, closed_at=T1, sealed_at=T2),
    "draining with drain_outcome": row(
        state="draining", opened_at=T0, closed_at=T1, drain_outcome="complete"
    ),
    "sealed without drain_outcome": row(state="sealed", opened_at=T0, closed_at=T1, sealed_at=T2),
    "sealed without sealed_at": row(
        state="sealed", drain_outcome="complete", opened_at=T0, closed_at=T1
    ),
    "sealed with bad drain_outcome": row(
        state="sealed", drain_outcome="partial", opened_at=T0, closed_at=T1, sealed_at=T2
    ),
    "sealed with failure_reason": row(
        state="sealed",
        drain_outcome="complete",
        failure_reason="x",
        opened_at=T0,
        closed_at=T1,
        sealed_at=T2,
    ),
    "failed without reason": row(state="failed", opened_at=T0),
    "failed with blank reason": row(state="failed", failure_reason="  ", opened_at=T0),
    "failed with drain_outcome": row(
        state="failed", failure_reason="x", drain_outcome="complete", opened_at=T0
    ),
    "failed with sealed_at": row(state="failed", failure_reason="x", opened_at=T0, sealed_at=T2),
    "failed without opened_at": row(state="failed", failure_reason="x"),
}


@pytest.mark.parametrize("cols", REFUSED.values(), ids=REFUSED.keys())
def test_inadmissible_rows_are_refused(url, cols):
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert(url, **cols)


ACCEPTED = {
    "planned": row(),
    "active": row(state="active", opened_at=T0),
    "closing": row(state="closing", opened_at=T0, closed_at=T1),
    "draining": row(state="draining", opened_at=T0, closed_at=T1),
    "sealed complete": row(
        state="sealed", drain_outcome="complete", opened_at=T0, closed_at=T1, sealed_at=T2
    ),
    "sealed incomplete": row(
        state="sealed", drain_outcome="incomplete", opened_at=T0, closed_at=T1, sealed_at=T2
    ),
    "failed from active": row(state="failed", failure_reason="x", opened_at=T0),
    "failed from closing": row(state="failed", failure_reason="x", opened_at=T0, closed_at=T1),
}


@pytest.mark.parametrize("cols", ACCEPTED.values(), ids=ACCEPTED.keys())
def test_admissible_rows_are_accepted(url, cols):
    assert _insert(url, **cols) > 0
