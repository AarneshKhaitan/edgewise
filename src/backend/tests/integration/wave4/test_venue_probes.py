"""Venue reachability probes between sessions (WAVE-04-ACCEPTANCE revision 2.14 row 9).

No test reaches a venue: every probe goes through an httpx MockTransport.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import psycopg
import pytest

from app.api.postgres_readers import PostgresFeedHealthReader
from app.core.config import Settings
from app.ingest import capture_requests as worker
from app.ingest.venue_probe import STATUS_ENDPOINTS, probe, probe_all
from tests.api.conftest import make_client
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("MON-01", level="foundation")]


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _raise(exc):
    def handler(request):
        raise exc

    return handler


@pytest.mark.parametrize(
    ("handler", "reachable", "failure"),
    [
        (lambda request: httpx.Response(200), True, None),
        (lambda request: httpx.Response(503), False, "http_error"),
        (_raise(httpx.ConnectTimeout("slow")), False, "timeout"),
        (_raise(httpx.ConnectError("refused")), False, "connect_failure"),
        (_raise(httpx.ConnectError("certificate verify failed")), False, "tls_failure"),
        (_raise(httpx.RemoteProtocolError("bad")), False, "transport_failure"),
    ],
)
def test_a_probe_reports_reachability_and_a_fixed_failure_kind(handler, reachable, failure):
    result = probe("kalshi", _client(handler))
    assert (result.reachable, result.failure) == (reachable, failure)
    assert result.latency_ms >= 0


def test_a_probe_asks_only_the_status_endpoints_and_sends_no_key():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200)

    client = _client(handler)
    for venue in STATUS_ENDPOINTS:
        probe(venue, client)
    assert [str(r.url) for r in seen] == list(STATUS_ENDPOINTS.values())
    assert all(r.method == "GET" and "authorization" not in r.headers for r in seen)


def test_probes_are_recorded_append_only_and_served_while_fresh(fresh_db):
    results = probe_all(fresh_db, _client(lambda request: httpx.Response(200)))
    assert {r.venue for r in results} == {"polymarket", "kalshi"}
    with connect(fresh_db, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM venue_probes").fetchone()[0] == 2
        with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
            conn.execute("UPDATE venue_probes SET reachable = false")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO venue_probes (venue_id, checked_at, reachable, failure) "
                "SELECT id, now(), true, 'timeout' FROM venues WHERE slug = 'kalshi'"
            )
    client = make_client(feed_health=PostgresFeedHealthReader(fresh_db))
    response = client.get("/api/feeds/health")
    assert_conforms("get", "/api/feeds/health", response)
    venues = {v["venue"]: v for v in response.json()["venues"]}
    assert venues["kalshi"]["state"] == "unknown"  # no session: captured-data health has nothing
    assert venues["kalshi"]["reachability"]["reachable"] is True
    assert venues["kalshi"]["reachability"]["failure"] is None


def test_a_stale_probe_is_never_served_as_current(fresh_db):
    with connect(fresh_db, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO venue_probes (venue_id, checked_at, reachable, latency_ms) "
            "SELECT id, %s, true, 300 FROM venues WHERE slug = 'kalshi'",
            (datetime.now(UTC) - timedelta(minutes=5),),
        )
    client = make_client(feed_health=PostgresFeedHealthReader(fresh_db))
    venues = {v["venue"]: v for v in client.get("/api/feeds/health").json()["venues"]}
    assert venues["kalshi"]["reachability"] is None


class _Log:
    def info(self, *_args, **_kwargs) -> None:
        pass


@pytest.mark.parametrize(("allow_live", "probes"), [(False, 0), (True, 1)])
def test_the_worker_probes_between_sessions_only_when_live_capture_is_enabled(
    fresh_db, tmp_path, monkeypatch, allow_live, probes
):
    calls = []
    monkeypatch.setattr(worker, "probe_all", lambda url: calls.append(url) or [])
    stops = iter([False, True])
    worker.run_capture_requests(
        Settings(
            _env_file=None,
            environment="development",
            database_url=fresh_db,
            blob_uri=(tmp_path / "blobs").as_uri(),
        ),
        allow_live=allow_live,
        stop_requested=lambda: next(stops, True),
        log=_Log(),
        poll_seconds=0,
    )
    assert len(calls) == probes
