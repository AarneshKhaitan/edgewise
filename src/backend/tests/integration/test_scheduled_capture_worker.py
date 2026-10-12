"""Scheduled worker tests use only an in-memory fake transport and synthetic adapters."""

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event, current_thread, main_thread

import pytest

from app.ingest.capture import create_attempt, digest_request
from app.ingest.capture_config import parse_capture_config
from app.ingest.capture_worker import VenueRuntime, run_scheduled_session
from app.ingest.live_capture import run_concurrent_live_session
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import AdapterContext, RawResponse
from app.ingest.session_lifecycle import SessionActivationError, activate_planned_session
from app.ingest.synthetic_adapters import SyntheticAlphaAdapter, SyntheticBetaAdapter
from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", "BR-04", level="foundation"),
]

START = datetime(2026, 10, 9, 8, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self):
        self.current = START

    def now(self):
        return self.current

    def sleep(self, seconds):
        self.current += timedelta(seconds=seconds)


class FixtureTransport:
    def __init__(self, failing_provider=None, first_status=200):
        self.failing_provider = failing_provider
        self.first_status = first_status
        self.calls = []

    def send(self, request):
        self.calls.append(request)
        assert request.headers["Accept-Encoding"] == "identity"
        if self.failing_provider and self.failing_provider in request.url:
            raise TimeoutError("synthetic timeout")
        return RawResponse(
            status=self.first_status if len(self.calls) == 1 else 200,
            received_at=START,
            response_url=request.url,
            headers={"Content-Type": "application/json"},
            body=b'{"events":[]}',
        )


def _config(adapters, *, attempt_ceiling, max_retries=0):
    return parse_capture_config(
        {
            "live_enabled": True,
            "active_session_id": 1,
            "gate_references": {
                "G1": "synthetic-test-only",
                "B1": "synthetic-test-only",
                "B11": "synthetic-test-only",
                "B13": "synthetic-test-only",
            },
            "max_attempts_per_session": attempt_ceiling,
            "max_retries_per_request": max_retries,
            "venues": [
                {
                    "provider_slug": adapter.provider_slug,
                    "venue_slug": adapter.venue_slug,
                    "cadence_seconds": 3600,
                    "retry_backoff_seconds": 1,
                    "credential_env": f"EDGEWISE_PROVIDER_{adapter.provider_slug.upper().replace('-', '_')}_TOKEN",
                }
                for adapter in adapters
            ],
        }
    )


def _seed_runtime(conn, adapter, schedule):
    provider_id = conn.execute(
        "INSERT INTO providers (slug, display_name, domain) VALUES (%s, %s, %s) RETURNING id",
        (adapter.provider_slug, adapter.provider_slug, "synthetic.invalid"),
    ).fetchone()[0]
    venue_id = conn.execute(
        "INSERT INTO venues (provider_id, slug, display_name, failure_domain, b1_reference, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (
            provider_id,
            adapter.venue_slug,
            adapter.venue_slug,
            f"failure-{adapter.venue_slug}",
            "synthetic-test-only",
            START,
        ),
    ).fetchone()[0]
    return VenueRuntime(
        schedule,
        provider_id,
        venue_id,
        adapter,
        AdapterContext("football", "cup"),
    )


def test_scheduled_capture_is_raw_first_and_drains_before_sealing(database_at, tmp_path):
    url = database_at("head")
    adapter = SyntheticAlphaAdapter()
    config = _config([adapter], attempt_ceiling=4)
    clock = FakeClock()
    transport = FixtureTransport()
    store = PayloadStore(tmp_path / "scheduled")

    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        runtime = _seed_runtime(conn, adapter, config.schedules[0])
        run_scheduled_session(
            conn,
            store,
            session_id=session_id,
            config=config,
            runtimes=[runtime],
            transport=transport,
            now=clock.now,
            sleep=clock.sleep,
            environ={config.schedules[0].credential_env: "synthetic-test-token"},
        )
        assert conn.execute(
            "SELECT state, drain_outcome FROM collection_sessions WHERE id = %s", (session_id,)
        ).fetchone() == ("sealed", "incomplete")
        assert conn.execute(
            "SELECT attempts, results, responses, no_result_at_seal "
            "FROM session_capture_counts WHERE session_id = %s",
            (session_id,),
        ).fetchone() == (4, 4, 4, 0)
        assert len(transport.calls) == 4
        refs = conn.execute(
            "SELECT payload_ref FROM poll_responses WHERE session_id = %s", (session_id,)
        ).fetchall()
        assert len(refs) == 4
        assert all(store.read(ref[0]) == b'{"events":[]}' for ref in refs)


def test_one_venue_timeout_does_not_block_another_venue(database_at, tmp_path):
    url = database_at("head")
    adapters = [SyntheticAlphaAdapter(), SyntheticBetaAdapter()]
    config = _config(adapters, attempt_ceiling=8)
    clock = FakeClock()
    transport = FixtureTransport(failing_provider="alpha.synthetic.invalid")

    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        runtimes = [
            _seed_runtime(conn, adapter, schedule)
            for adapter, schedule in zip(adapters, config.schedules, strict=True)
        ]
        run_scheduled_session(
            conn,
            PayloadStore(tmp_path / "isolation"),
            session_id=session_id,
            config=config,
            runtimes=runtimes,
            transport=transport,
            now=clock.now,
            sleep=clock.sleep,
            environ={
                schedule.credential_env: "synthetic-test-token" for schedule in config.schedules
            },
        )
        rows_by_venue = conn.execute(
            "SELECT v.slug, c.attempts, c.responses, c.failed_results "
            "FROM venue_capture_counts c JOIN venues v ON v.id = c.venue_id "
            "WHERE c.session_id = %s AND v.slug = ANY(%s) ORDER BY v.slug",
            (session_id, [adapter.venue_slug for adapter in adapters]),
        ).fetchall()
        assert rows_by_venue == [
            (adapters[0].venue_slug, 4, 0, 4),
            (adapters[1].venue_slug, 4, 4, 0),
        ]
        assert (
            conn.execute(
                "SELECT count(DISTINCT v.failure_domain) FROM venue_capture_counts c "
                "JOIN venues v ON v.id = c.venue_id WHERE c.session_id = %s AND v.slug = ANY(%s)",
                (session_id, [adapter.venue_slug for adapter in adapters]),
            ).fetchone()[0]
            == 2
        )


def test_scheduled_session_seals_complete_when_planned_window_ends_normally(database_at, tmp_path):
    url = database_at("head")
    adapter = SyntheticAlphaAdapter()
    config = _config([adapter], attempt_ceiling=10)
    clock = FakeClock()
    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        runtime = _seed_runtime(conn, adapter, config.schedules[0])
        run_scheduled_session(
            conn,
            PayloadStore(tmp_path / "normal-window"),
            session_id=session_id,
            config=config,
            runtimes=[runtime],
            transport=FixtureTransport(),
            now=clock.now,
            sleep=clock.sleep,
            environ={config.schedules[0].credential_env: "synthetic-test-token"},
        )
        assert conn.execute(
            "SELECT state, drain_outcome FROM collection_sessions WHERE id=%s", (session_id,)
        ).fetchone() == ("sealed", "complete")


def test_scheduled_shutdown_seals_incomplete_after_accepted_work_drains(database_at, tmp_path):
    url = database_at("head")
    adapter = SyntheticAlphaAdapter()
    config = _config([adapter], attempt_ceiling=10)
    clock = FakeClock()
    stopping = Event()

    class StopAfterOneRequest(FixtureTransport):
        def send(self, request):
            response = super().send(request)
            stopping.set()
            return response

    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        runtime = _seed_runtime(conn, adapter, config.schedules[0])
        run_scheduled_session(
            conn,
            PayloadStore(tmp_path / "shutdown"),
            session_id=session_id,
            config=config,
            runtimes=[runtime],
            transport=StopAfterOneRequest(),
            now=clock.now,
            sleep=clock.sleep,
            environ={config.schedules[0].credential_env: "synthetic-test-token"},
            stop_requested=stopping.is_set,
        )
        assert conn.execute(
            "SELECT state, drain_outcome FROM collection_sessions WHERE id=%s", (session_id,)
        ).fetchone() == ("sealed", "incomplete")


def test_concurrent_worker_interrupt_seals_incomplete(database_at, tmp_path):
    url = database_at("head")
    adapter = SyntheticAlphaAdapter()
    config = _config([adapter], attempt_ceiling=10)
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        conn.execute(
            "UPDATE collection_sessions SET planned_start=%s, planned_end=%s WHERE id=%s",
            (now - timedelta(seconds=1), now + timedelta(minutes=1), session_id),
        )
        runtime = _seed_runtime(conn, adapter, config.schedules[0])

    def interrupt_main_sleep(seconds):
        if current_thread() is main_thread():
            raise KeyboardInterrupt
        time.sleep(seconds)

    with pytest.raises(KeyboardInterrupt):
        run_concurrent_live_session(
            url,
            PayloadStore(tmp_path / "interrupted"),
            config=replace(config, active_session_id=session_id),
            runtimes=[runtime],
            transport=FixtureTransport(),
            environ={config.schedules[0].credential_env: "synthetic-test-token"},
            sleep=interrupt_main_sleep,
        )
    with connect(url, autocommit=True) as conn:
        assert conn.execute(
            "SELECT state, drain_outcome FROM collection_sessions WHERE id=%s", (session_id,)
        ).fetchone() == ("sealed", "incomplete")


def test_rate_limit_retry_is_a_new_attempt_and_remains_within_session_budget(database_at, tmp_path):
    url = database_at("head")
    adapter = SyntheticAlphaAdapter()
    config = _config([adapter], attempt_ceiling=5, max_retries=1)
    clock = FakeClock()
    transport = FixtureTransport(first_status=429)

    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        runtime = _seed_runtime(conn, adapter, config.schedules[0])
        run_scheduled_session(
            conn,
            PayloadStore(tmp_path / "retry"),
            session_id=session_id,
            config=config,
            runtimes=[runtime],
            transport=transport,
            now=clock.now,
            sleep=clock.sleep,
            environ={config.schedules[0].credential_env: "synthetic-test-token"},
        )
        assert conn.execute(
            "SELECT attempts, results, responses, failed_results, no_result_at_seal "
            "FROM session_capture_counts WHERE session_id = %s",
            (session_id,),
        ).fetchone() == (5, 5, 4, 1, 0)
        assert len(transport.calls) == 5


def test_concurrent_live_loops_isolate_provider_failure_and_seal(database_at, tmp_path):
    url = database_at("head")
    adapters = [SyntheticAlphaAdapter(), SyntheticBetaAdapter()]
    config = _config(adapters, attempt_ceiling=8)
    transport = FixtureTransport(failing_provider="alpha.synthetic.invalid")
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        conn.execute(
            "UPDATE collection_sessions SET planned_start=%s, planned_end=%s WHERE id=%s",
            (now - timedelta(seconds=1), now + timedelta(seconds=10), session_id),
        )
        runtimes = [
            _seed_runtime(conn, adapter, schedule)
            for adapter, schedule in zip(adapters, config.schedules, strict=True)
        ]
    live_config = replace(config, active_session_id=session_id)
    run_concurrent_live_session(
        url,
        PayloadStore(tmp_path / "concurrent-live"),
        config=live_config,
        runtimes=runtimes,
        transport=transport,
        environ={schedule.credential_env: "synthetic-test-token" for schedule in config.schedules},
    )
    with connect(url, autocommit=True) as conn:
        rows_by_venue = conn.execute(
            "SELECT v.slug, c.attempts, c.responses, c.failed_results "
            "FROM venue_capture_counts c JOIN venues v ON v.id=c.venue_id "
            "WHERE c.session_id=%s AND v.slug = ANY(%s) ORDER BY v.slug",
            (session_id, [adapter.venue_slug for adapter in adapters]),
        ).fetchall()
        assert conn.execute(
            "SELECT state, drain_outcome FROM collection_sessions WHERE id=%s", (session_id,)
        ).fetchone() == ("sealed", "incomplete")
        assert rows_by_venue == [
            (adapters[0].venue_slug, 4, 0, 4),
            (adapters[1].venue_slug, 4, 4, 0),
        ]


def test_postgres_session_activation_race_has_one_winner_and_no_loser_attempt(database_at):
    url = database_at("head")
    instant = datetime.now(UTC)
    barrier = Barrier(2)
    request_digest = digest_request("GET", "https://synthetic.invalid/read")

    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        provider_id = rows.new_provider(conn)
        venue_id = conn.execute(
            "SELECT id FROM venues WHERE provider_id=%s", (provider_id,)
        ).fetchone()[0]
        conn.execute(
            "UPDATE collection_sessions SET planned_start=%s, planned_end=%s WHERE id=%s",
            (instant - timedelta(seconds=1), instant + timedelta(minutes=1), session_id),
        )

    def worker_claim():
        with connect(url) as conn, conn.transaction():
            barrier.wait(timeout=10)
            try:
                activate_planned_session(conn, session_id=session_id, opened_at=instant)
            except SessionActivationError:
                return "lost"
            create_attempt(
                conn,
                session_id=session_id,
                provider_id=provider_id,
                venue_id=venue_id,
                requested_at=instant,
                request_digest=request_digest,
                max_attempts_per_session=2,
            )
            return "won"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker_claim) for _ in range(2)]
        results = [future.result(timeout=30) for future in futures]

    assert sorted(results) == ["lost", "won"]
    with connect(url, autocommit=True) as conn:
        assert (
            conn.execute(
                "SELECT state FROM collection_sessions WHERE id=%s", (session_id,)
            ).fetchone()[0]
            == "active"
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM poll_attempts WHERE session_id=%s", (session_id,)
            ).fetchone()[0]
            == 1
        )
