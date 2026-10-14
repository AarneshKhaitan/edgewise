"""`observed_at` beside `detected_at` (WAVE-04-ACCEPTANCE revision 2.14).

`detected_at` stays the decision time; `observed_at` is the triggering market snapshot's
`received_ts`. A batch scope makes every decision at processing time, so the two differ by however
long processing lagged the market — and the market time is what the UI shows and ages quotes from.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest

from app.api.postgres_readers import PostgresDiscrepancyReader
from app.detector.worker import DetectorConfig, consume_batch
from tests.api.conftest import make_client
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.support import evaluation as ev
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]

LATER = timedelta(minutes=7)  # processing ran seven minutes after the market observation


def _scope(url: str) -> int:
    at = ev.T_EARLY
    quotes = [
        (0, Decimal(".70"), None, at),
        (1, Decimal(".50"), None, at + timedelta(seconds=20)),
    ]
    derivation, _ = _backlog_history(url, quotes)
    return consume_batch(
        url, DetectorConfig("observed", derivation, batch_size=10), now=at + LATER
    )["scope_id"]


def test_the_detector_records_the_market_time_and_the_decision_time(fresh_db):
    scope = _scope(fresh_db)
    with connect(fresh_db, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT d.observed_at, d.detected_at, ms.received_ts FROM discrepancies d "
            "JOIN detector_inputs di ON di.scope_id = d.scope_id AND di.seq = d.seq "
            "JOIN market_snapshots ms ON ms.id = di.market_snapshot_id WHERE d.scope_id = %s",
            (scope,),
        ).fetchall()
    assert rows
    for observed, detected, snapshot in rows:
        assert observed == snapshot  # the triggering snapshot's own time
        assert detected == ev.T_EARLY + LATER  # the processing time, kept for audit
        assert observed < detected


def test_observed_at_is_immutable_and_never_after_the_decision(fresh_db):
    scope = _scope(fresh_db)
    with connect(fresh_db, autocommit=True) as conn:
        did = conn.execute(
            "SELECT id FROM discrepancies WHERE scope_id = %s LIMIT 1", (scope,)
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.RestrictViolation):
            conn.execute("UPDATE discrepancies SET observed_at = now() WHERE id = %s", (did,))
        conn.execute("SET session_replication_role = replica")  # past the trigger, to the CHECK
        with pytest.raises(psycopg.errors.CheckViolation, match="observed_before_detected"):
            conn.execute(
                "UPDATE discrepancies SET observed_at = detected_at + interval '1 second' "
                "WHERE id = %s",
                (did,),
            )
        conn.execute("SET session_replication_role = origin")


def test_the_api_serves_market_time_and_ages_quotes_from_it(fresh_db):
    scope = _scope(fresh_db)
    with connect(fresh_db, autocommit=True) as conn:
        did, observed, detected = conn.execute(
            "SELECT id, observed_at, detected_at FROM discrepancies WHERE scope_id = %s "
            "ORDER BY id LIMIT 1",
            (scope,),
        ).fetchone()
    client = make_client(discrepancies=PostgresDiscrepancyReader(fresh_db))
    page = client.get("/api/discrepancies?limit=10")
    assert_conforms("get", "/api/discrepancies", page)
    detail = client.get(f"/api/discrepancies/{did}")
    assert_conforms("get", "/api/discrepancies/{id}", detail)
    body = detail.json()
    parse = datetime.fromisoformat
    assert parse(body["observed_at"]) == observed.astimezone(UTC)
    assert parse(body["detected_at"]) == detected.astimezone(UTC)
    for venue in body["venues"]:
        quoted = parse(venue["observed_at"])
        assert venue["freshness_seconds"] == int((observed - quoted).total_seconds())
        assert venue["freshness_seconds"] < LATER.total_seconds()  # not inflated by processing lag
