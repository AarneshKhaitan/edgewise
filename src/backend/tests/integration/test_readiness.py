import asyncio
import os
import time

import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.api.probes import Probe
from app.core.config import Settings

PG, RD = "postgres", "redis"


pytestmark = pytest.mark.req("MON-01", "SEC-07", level="foundation")


def _client(*probes: Probe, deadline_ms: int = 500) -> TestClient:
    settings = Settings(_env_file=None, ready_deadline_ms=deadline_ms)
    return TestClient(create_app(settings, list(probes)))


def _fixed(state: str):
    async def check() -> str:
        return state

    return check


async def _wedged() -> str:
    await asyncio.sleep(30)
    return "up"


def test_all_up_is_ok_200():
    r = _client(Probe(PG, True, _fixed("up")), Probe(RD, False, _fixed("up"))).get("/ready")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_optional_down_is_degraded_200():
    r = _client(Probe(PG, True, _fixed("up")), Probe(RD, False, _fixed("down"))).get("/ready")
    assert r.status_code == 200 and r.json()["status"] == "degraded"
    assert r.json()["dependencies"][RD] == {"class": "optional", "state": "down"}


def test_required_down_is_unavailable_503():
    r = _client(Probe(PG, True, _fixed("down")), Probe(RD, False, _fixed("up"))).get("/ready")
    assert r.status_code == 503 and r.json()["status"] == "unavailable"


def test_endpoint_bounded_when_both_dependencies_wedged():
    client = _client(Probe(PG, True, _wedged), Probe(RD, False, _wedged))
    start = time.perf_counter()
    r = client.get("/ready")
    elapsed = time.perf_counter() - start
    assert elapsed <= 0.75, f"/ready took {elapsed:.3f}s; probes may be running sequentially"
    states = {k: v["state"] for k, v in r.json()["dependencies"].items()}
    assert states == {PG: "timeout", RD: "timeout"}
    assert r.status_code == 503


def test_body_has_no_connection_detail():
    async def boom() -> str:
        raise ConnectionError("could not connect to db.internal:5432 password=hunter2")

    r = _client(Probe(PG, True, boom), Probe(RD, False, _fixed("up"))).get("/ready")
    assert "db.internal" not in r.text and "5432" not in r.text and "hunter2" not in r.text
    assert set(r.json()) == {"status", "dependencies", "checked_at"}


@pytest.mark.requires_services
def test_real_services_all_up():
    r = TestClient(create_app(Settings(_env_file=None))).get("/ready")
    assert r.status_code == 200 and r.json()["status"] == "ok", r.text


@pytest.mark.requires_services
def test_real_redis_down_is_degraded():
    s = Settings(_env_file=None, redis_url="redis://127.0.0.1:1/0")
    r = TestClient(create_app(s)).get("/ready")
    assert r.status_code == 200 and r.json()["status"] == "degraded"


@pytest.mark.requires_services
def test_postgres_probe_work_is_bounded_in_the_driver():
    """A stalled server cannot pin a worker thread past the probe's own budget.

    Cancelling the readiness task when the deadline expires does not stop the thread
    running `asyncio.to_thread`, so the bound has to live in the driver. This drives a
    deliberately long query through the same connection options the probe uses and
    asserts the driver aborts it, rather than asserting that asyncio gave up waiting.
    """
    import psycopg

    from app.api.probes import _PROBE_CONNECT_TIMEOUT_S, _PROBE_STATEMENT_TIMEOUT_MS

    url = os.environ["EDGEWISE_DATABASE_URL"].replace("postgresql+psycopg", "postgresql")
    budget_s = _PROBE_STATEMENT_TIMEOUT_MS / 1000
    start = time.perf_counter()
    with (
        pytest.raises(psycopg.errors.QueryCanceled),
        psycopg.connect(
            url,
            connect_timeout=_PROBE_CONNECT_TIMEOUT_S,
            options=f"-c statement_timeout={_PROBE_STATEMENT_TIMEOUT_MS}",
        ) as conn,
    ):
        conn.execute("SELECT pg_sleep(30)")
    elapsed = time.perf_counter() - start
    assert elapsed < budget_s + 2, f"driver did not abort the query: took {elapsed:.2f}s"


def test_no_dependencies_is_ok_not_a_crash():
    """With nothing to probe, /ready has nothing to report down (asyncio.wait rejects an empty set)."""
    r = _client().get("/ready")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["dependencies"] == {}
