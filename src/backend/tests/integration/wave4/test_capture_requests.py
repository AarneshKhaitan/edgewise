"""Capture sessions requested from the dashboard, and the demo origin (revision 2.14 rows 5-6).

The API records a request as `edgewise_app` through one granted procedure; the capture worker
claims, attaches and finishes it. A demo session runs the real capture → derivation → detector path
over bodies recorded in an earlier live session, and every row derived from it is served as `demo`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest

from app.api.postgres_readers import (
    PostgresDiscrepancyReader,
    PostgresEvaluationReader,
    PostgresSessionReader,
)
from app.core.config import Settings
from app.evaluation import dev_analysts
from app.explain.demo_news import DemoNewsEvidenceSource
from app.explain.first_party import FirstPartyEvidenceSource
from app.ingest import capture_requests as worker
from app.ingest.capture_config import parse_capture_config
from app.ingest.capture_queue import PostgresCaptureRequests
from app.ingest.demo_world import (
    DEMO_MAPPING,
    DEMO_POLICY,
    PROFILES,
    DemoWorldTransport,
    load_demo_mapping,
    seed_demo_mapping,
)
from app.ingest.live_capture import run_concurrent_live_session
from app.ingest.live_runtime import _provider_runtimes
from app.ingest.live_session import (
    DEMO_SCOPE_KEY,
    capture_config,
    derive_sealed_session,
    detector_config,
    run_detector,
)
from app.ingest.payload_store import PayloadStore
from tests.api.conftest import make_client
from tests.integration.test_wave2_live_session import MAPPING, _policy
from tests.integration.wave4.test_evaluation_api import as_app
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("PROC-04", "PROC-05", level="foundation"),
]


class _Log:
    def __init__(self):
        self.events = []

    def info(self, event, **fields) -> None:
        self.events.append((event, fields))


def _client(url: str, identity: str = "privileged"):
    app_url = as_app(url)
    return make_client(
        identity=identity,
        evaluation=PostgresEvaluationReader(app_url),
        sessions=PostgresSessionReader(app_url),
        capture=PostgresCaptureRequests(app_url),
    )


def _settings(url: str, blobs) -> Settings:
    return Settings(
        _env_file=None, environment="development", database_url=url, blob_uri=blobs.as_uri()
    )


@pytest.fixture
def world(fresh_db):
    with connect(fresh_db, autocommit=True) as conn:
        analysts = dev_analysts.provision(conn)
    return fresh_db, analysts


def _session(url: str, origin: str) -> int:
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        return conn.execute(
            "INSERT INTO collection_sessions (state, planned_start, planned_end, origin) "
            "VALUES ('planned', %s, %s, %s) RETURNING id",
            (now - timedelta(seconds=1), now + timedelta(seconds=2.5), origin),
        ).fetchone()[0]


def _capture(url: str, store: PayloadStore, session_id: int, transport) -> None:
    config = parse_capture_config(capture_config(_policy(), str(MAPPING), session_id, 1))
    run_concurrent_live_session(
        url, store, config=config, runtimes=_provider_runtimes(url, config), transport=transport
    )


# --- the request queue ---------------------------------------------------------------------------


def test_an_administrator_requests_a_session_and_a_second_is_refused_while_one_is_open(world):
    url, _ = world
    client = _client(url)
    created = client.post("/api/capture-requests", json={"origin": "demo", "minutes": 1})
    assert created.status_code == 202
    assert_conforms("post", "/api/capture-requests", created)
    assert created.json()["state"] == "requested" and created.json()["session_id"] is None

    again = client.post("/api/capture-requests", json={"origin": "live", "minutes": 2})
    assert again.status_code == 409
    listed = client.get("/api/capture-requests")
    assert_conforms("get", "/api/capture-requests", listed)
    assert [r["id"] for r in listed.json()["items"]] == [created.json()["id"]]


@pytest.mark.parametrize(
    "body",
    [
        {"origin": "replay", "minutes": 1},
        {"origin": "demo", "minutes": 0},
        {"origin": "demo", "minutes": 6},
        {"origin": "demo"},
        {"origin": "demo", "minutes": 1, "session_id": "1"},
    ],
)
def test_a_malformed_request_is_refused_before_anything_is_written(world, body):
    url, _ = world
    response = _client(url).post("/api/capture-requests", json=body)
    assert response.status_code == 422
    with connect(url, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM capture_requests").fetchone()[0] == 0


def test_an_analyst_sees_the_queue_but_cannot_request_a_session(world):
    url, _ = world
    client = _client(url, identity="analyst")
    assert client.get("/api/capture-requests").status_code == 200
    refused = client.post("/api/capture-requests", json={"origin": "demo", "minutes": 1})
    assert refused.status_code == 403


def test_the_worker_claims_attaches_and_finishes_and_the_origin_must_match(world):
    url, analysts = world
    with connect(url, autocommit=True) as conn:
        rid = conn.execute(
            "SELECT request_capture_session(%s, 'demo', 1)", (analysts["privileged"],)
        ).fetchone()[0]
    assert worker.claim(url) == (rid, "demo", 1)
    assert worker.claim(url) is None  # running, so nothing else to claim
    live = _session(url, "live")
    with pytest.raises(psycopg.errors.CheckViolation, match="not a demo session"):
        worker._attach(url, rid, live)
    demo = _session(url, "demo")
    worker._attach(url, rid, demo)
    worker._finish(url, rid, None)
    with connect(url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT state, session_id, finished_at IS NOT NULL FROM capture_requests WHERE id=%s",
            (rid,),
        ).fetchone()
        assert row == ("done", demo, True)
        with pytest.raises(psycopg.errors.RestrictViolation, match="origin is fixed"):
            conn.execute("UPDATE collection_sessions SET origin = 'live' WHERE id = %s", (demo,))


# --- the worker's refusals -----------------------------------------------------------------------


def test_a_live_request_fails_without_any_call_unless_the_operator_enabled_live_capture(
    world, tmp_path
):
    url, analysts = world
    with connect(url, autocommit=True) as conn:
        conn.execute("SELECT request_capture_session(%s, 'live', 1)", (analysts["privileged"],))

    def never(*_args, **_kwargs):
        raise AssertionError("no session may be planned")

    request = worker.claim(url)
    reason = worker.handle(
        _settings(url, tmp_path), request, allow_live=False, log=_Log(), run=never
    )
    assert reason == worker.LIVE_DISABLED
    with connect(url, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM collection_sessions").fetchone()[0] == 0
        assert conn.execute("SELECT state, failure_reason FROM capture_requests").fetchone() == (
            "failed",
            worker.LIVE_DISABLED,
        )


def test_a_failing_session_is_recorded_with_a_fixed_sentence_never_the_exception_text(
    world, tmp_path
):
    url, analysts = world
    with connect(url, autocommit=True) as conn:
        conn.execute("SELECT request_capture_session(%s, 'live', 1)", (analysts["privileged"],))

    def boom(*_args, **_kwargs):
        raise RuntimeError("secret detail from a provider")

    reason = worker.handle(
        _settings(url, tmp_path), worker.claim(url), allow_live=True, log=_Log(), run=boom
    )
    assert reason == worker.SESSION_FAILED
    listed = _client(url).get("/api/capture-requests").json()["items"]
    assert listed[0]["failure_reason"] == worker.SESSION_FAILED
    assert "secret" not in str(listed)


# --- the demo origin, end to end -------------------------------------------------------------------


def _demo_policy() -> dict:
    policy = json.loads(DEMO_POLICY.read_text(encoding="utf-8"))
    policy["values"]["poll_cadence_seconds"] = 1  # compressed cadence for the test
    return policy


def test_each_demo_session_makes_one_market_per_topic_disagree_by_four_to_six_points():
    mapping = load_demo_mapping()
    covered = set()
    for rotation in range(3):
        transport = DemoWorldTransport(mapping, rotation=rotation)
        assert len(transport.diverging) == 2
        topics_hit = {mapping.document["topics"][slug] for slug in transport.diverging}
        assert topics_hit == {"politics", "geopolitics"}
        covered |= transport.diverging
    assert covered == {e["slug"] for e in mapping.document["events"]}  # three sessions, all six
    assert not covered & {"fomc-2026-10-hike-25bps", "fomc-2026-10-hold"}


def test_a_demo_session_simulates_world_events_and_everything_from_it_is_served_as_demo(
    fresh_db, tmp_path
):
    url = fresh_db
    store = PayloadStore(tmp_path / "blobs")
    mapping = load_demo_mapping()
    with connect(url, autocommit=True) as conn:
        seed_demo_mapping(conn, mapping)
        seed_demo_mapping(conn, mapping)  # idempotent
    policy = _demo_policy()
    demo = _session(url, "demo")
    transport = DemoWorldTransport(mapping, rotation=0, seed=7)
    config = parse_capture_config(capture_config(policy, str(DEMO_MAPPING), demo, 1))
    run_concurrent_live_session(
        url, store, config=config, runtimes=_provider_runtimes(url, config), transport=transport
    )
    derivation = derive_sealed_session(
        url, store, session_id=demo, mapping=mapping, mapping_version=1
    )
    detected = run_detector(url, detector_config(policy, derivation, scope_key=DEMO_SCOPE_KEY))
    assert detected["claimed"] > 0

    with connect(url, autocommit=True) as conn:
        found = conn.execute(
            "SELECT e.slug, d.statistic FROM discrepancies d JOIN events e ON e.id = d.event_id"
        ).fetchall()
    assert found
    assert {slug for slug, _ in found} == transport.diverging  # agreeing markets never qualify
    assert all(Decimal("0.04") <= stat <= Decimal("0.06") for _, stat in found)

    # revision 2.14 row 7: the evidence states Kalshi's implied ask, and the lagging book's age gap
    with connect(url, autocommit=True) as conn:
        episodes = dict(
            conn.execute(
                "SELECT e.slug, max(d.episode_id) FROM discrepancies d "
                "JOIN events e ON e.id = d.event_id GROUP BY e.slug"
            ).fetchall()
        )
        source = FirstPartyEvidenceSource(conn)
        far = datetime.now(UTC) + timedelta(days=1)
        facts = {
            slug: [json.loads(i.body) for i in source.candidates(episode_id=ep, cutoff=far)]
            for slug, ep in episodes.items()
        }
        news_by = {
            slug: DemoNewsEvidenceSource(conn).candidates(episode_id=ep, cutoff=far)
            for slug, ep in episodes.items()
        }
    for slug, items in facts.items():
        books = {f["venue"]: f for f in items if f["kind"] == "liquidity_context"}
        assert books["kalshi"]["book_state"] == "two_sided"
        assert books["kalshi"]["ask_basis"] == "implied_from_opposite_bid"
        assert books["polymarket"]["ask_basis"] == "direct"
        ages = {f["venue"]: f for f in items if f["kind"] == "quote_age"}
        lag = ages["polymarket"]
        story = PROFILES[slug][1]
        assert lag["lags_freshest_beyond_alignment"] == (story == "lagging")
        assert books["kalshi"]["displayed_depth"].startswith("15" if story == "thin" else "2500")
        news = news_by[slug]
        assert len(news) == (1 if story == "news" else 0)
        assert all(n.source_id == "edgewise-demo-simulated-news" for n in news)
        assert all(json.loads(n.body)["simulated"] is True for n in news)

    client = make_client(
        discrepancies=PostgresDiscrepancyReader(url), sessions=PostgresSessionReader(url)
    )
    sessions = client.get("/api/sessions")
    assert_conforms("get", "/api/sessions", sessions)
    assert [(s["id"], s["origin"]) for s in sessions.json()["items"]] == [(str(demo), "demo")]
    page = client.get("/api/discrepancies?limit=50")
    assert_conforms("get", "/api/discrepancies", page)
    items = page.json()["items"]
    assert items and {item["origin"] for item in items} == {"demo"}
    detail = client.get(f"/api/discrepancies/{items[0]['id']}")
    assert_conforms("get", "/api/discrepancies/{id}", detail)
    assert detail.json()["origin"] == "demo"


def test_the_operator_may_choose_which_demo_markets_disagree(monkeypatch):
    mapping = load_demo_mapping()
    chosen = DemoWorldTransport(mapping, rotation=0, diverging={"demo-us-iran-deal-2027"})
    assert chosen.diverging == {"demo-us-iran-deal-2027"}
    for bad in (set(), {"fomc-2026-10-hike-25bps"}):
        with pytest.raises(ValueError, match="named demo markets"):
            DemoWorldTransport(mapping, rotation=0, diverging=bad)
    monkeypatch.setenv("EDGEWISE_DEMO_DIVERGE", " demo-us-iran-deal-2027 , ")
    assert worker.chosen_demo_markets() == {"demo-us-iran-deal-2027"}
    monkeypatch.delenv("EDGEWISE_DEMO_DIVERGE")
    assert worker.chosen_demo_markets() is None
